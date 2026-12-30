"""Three agents connected as a LangGraph: call -> detail -> decide -> human."""
from typing import Optional, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

import db
import llm

MENU = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."
CHOICES = {"1": ("confirm", "Thank you, your visit is confirmed."),
           "2": ("cancel", "Your visit is cancelled."),
           "3": ("reschedule", "Sure, let us find another time.")}


class State(TypedDict, total=False):
    visit_id: int
    keys: list          # simulated key presses; None means ask on the keyboard
    reply: Optional[str]
    outcome: str
    transcript: list
    details: dict
    faq_missing: bool
    reason: str
    needs_human: bool


def say(log, who, text):
    print(f"  {who}: {text}")
    log.append({"who": who, "text": text})


def calling_agent(s: State):
    vid, log = s["visit_id"], []
    (blocked,), = db.query("SELECT c.do_not_call FROM visits v JOIN customers c "
                           "ON c.id=v.customer_id WHERE v.id=%s", vid)
    if blocked:
        return {"outcome": "opted_out", "transcript": log}
    keys, outcome = s.get("keys"), "no_answer"
    for attempt in range(1, 4):
        if keys is None:
            key = input(f"  {MENU} (Enter = no answer) > ").strip()
        else:
            if attempt > len(keys):
                break
            key = keys[attempt - 1]
        say(log, "agent", MENU)
        say(log, "customer", key or "(no answer)")
        choice = CHOICES.get(key)
        outcome = choice[0] if choice else ("wrong_key" if key else "no_answer")
        db.query("INSERT INTO call_responses (visit_id, attempt, key_pressed, outcome) "
                 "VALUES (%s,%s,%s,%s)", vid, attempt, key, outcome)
        if choice:
            say(log, "agent", choice[1])
            break
        if key:
            say(log, "agent", "Sorry, that is not a valid option.")
        elif attempt == 2:  # at most one retry for no answer
            break
    return {"outcome": outcome, "transcript": log}


def detail_agent(s: State):
    log = s["transcript"]
    say(log, "agent", "Please tell us the problem, a landmark and your preferred time.")
    text = s.get("reply")
    if text is None:
        text = input("  you > ")
    say(log, "customer", text)
    d = llm.extract(text)
    db.save("extractions", {"visit_id": s["visit_id"], "text": text, "json": d.model_dump()})
    missing = False
    if d.question:
        a = llm.answer_faq(d.question)
        missing = not a.found
        say(log, "agent", a.answer if a.found else
            "I do not have that information. A team member will call you.")
    return {"details": d.model_dump(), "transcript": log, "faq_missing": missing}


def decision_agent(s: State):
    vid, outcome, d = s["visit_id"], s["outcome"], s.get("details") or {}
    (slot, cust), = db.query("SELECT slot, customer_id FROM visits WHERE id=%s", vid)
    intent, wanted = d.get("intent"), d.get("preferred_slot")
    human, status, free, move = True, "needs_review", False, None

    if outcome == "opted_out":
        reason = "Customer opted out of calls; confirm by another channel."
    elif intent == "do_not_call":
        db.query("UPDATE customers SET do_not_call=TRUE WHERE id=%s", cust)
        status, reason = "opted_out", "Asked not to be called; flag saved, staff to check visit."
    elif d.get("urgent"):
        status, reason = "urgent", "Safety risk reported; human must call now."
        say(s["transcript"], "agent", "Please switch off and unplug the appliance now.")
    elif outcome == "cancel" or intent == "cancel":
        human, status, free, reason = False, "cancelled", True, "Cancelled; slot freed."
    elif intent == "not_home":
        status, free, reason = "not_home", True, "Will not be home; slot freed, rebook by phone."
    elif outcome in ("no_answer", "wrong_key"):
        reason = f"No valid confirmation ({outcome}); slot held until staff follow up."
    elif intent == "unclear" or not d.get("slot_certain", True):
        reason = "Time or intent unclear; original slot held."
    elif wanted and (wanted != slot or outcome == "reschedule"):
        move = wanted
    elif outcome == "reschedule":
        reason = "Wants to reschedule but gave no time."
    elif s.get("faq_missing"):
        reason = "Question not in FAQ; visit held for callback."
    else:
        human, status, move, reason = False, "confirmed", slot, "Confirmed; booked."

    if move:
        try:
            tech = db.book(move, visit_id=vid)
            human = bool(s.get("faq_missing"))
            status = "confirmed"
            reason = f"Booked {move} with technician {tech}." + (
                " Callback for unanswered question." if human else "")
        except db.SlotFull:
            human, status = True, "needs_review"
            reason = f"{move} is full; old {slot} booking held, staff to offer another time."
            say(s["transcript"], "agent", f"Sorry, {move} is full. We will call with options.")
    if free:
        db.query("DELETE FROM schedule WHERE visit_id=%s", vid)
    db.query("UPDATE visits SET status=%s WHERE id=%s", status, vid)
    db.save("transcripts", {"visit_id": vid, "turns": s["transcript"]})
    db.save("decisions", {"visit_id": vid, "status": status, "reason": reason,
                          "needs_human": human})
    print(f"  -> {reason}")
    return {"reason": reason, "needs_human": human}


def human_handoff(s: State):
    note = interrupt({"visit_id": s["visit_id"], "reason": s["reason"]})  # graph pauses here
    db.save("decisions", {"visit_id": s["visit_id"], "reviewer_note": note})
    return {}


def fill_waiting_list():
    for wid, slot in db.query("SELECT id, slot FROM waiting_list WHERE NOT filled ORDER BY id"):
        try:
            tech = db.book(slot, waiting_id=wid, state="offer_pending")
            db.query("UPDATE waiting_list SET filled=TRUE WHERE id=%s", wid)
            reason, human = f"W{wid}: {slot} free with technician {tech}; confirm by call.", False
        except db.SlotFull:
            reason, human = f"W{wid}: {slot} is full; stays on waiting list.", False
        db.save("decisions", {"waiting_id": wid, "reason": reason, "needs_human": human})
        print(f"  -> {reason}")


def build_graph():
    g = StateGraph(State)
    for name, node in [("call", calling_agent), ("detail", detail_agent),
                       ("decide", decision_agent), ("human", human_handoff)]:
        g.add_node(name, node)
    g.add_edge(START, "call")
    g.add_conditional_edges("call", lambda s: "detail" if s["outcome"] in
                            ("confirm", "reschedule") else "decide", ["detail", "decide"])
    g.add_edge("detail", "decide")
    g.add_conditional_edges("decide", lambda s: "human" if s["needs_human"] else END,
                            ["human", END])
    g.add_edge("human", END)
    return g.compile(checkpointer=InMemorySaver())
