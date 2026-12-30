"""python main.py [--review] | python main.py live <visit_id> | python main.py fail"""
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from langgraph.types import Command

import agents
import db

load_dotenv()


def run(graph, vid, sc):
    print(f"\nVisit {vid}")
    cfg = {"configurable": {"thread_id": str(vid)}, "run_name": f"visit-{vid}"}
    state = {"visit_id": vid, "keys": sc.get("keys"), "reply": sc.get("reply")}
    return graph.invoke(state, cfg), cfg


def main():
    db.init()
    graph = agents.build_graph()
    args = sys.argv[1:]
    if args[:1] == ["fail"]:  # deliberate failure, for the failed LangSmith trace
        os.environ["MODEL"] = "groq:model-that-does-not-exist"
        run(graph, 1, {"keys": ["1"], "reply": "AC kharab hai"})
        return
    if args[:1] == ["live"]:
        run(graph, int(args[1]), {"keys": None})
        return
    scenarios = json.loads(Path(__file__).with_name("scenarios.json").read_text())
    rows = []
    for vid, sc in scenarios.items():
        out, cfg = run(graph, int(vid), sc)
        if "__interrupt__" in out and "--review" in args:
            graph.invoke(Command(resume=input("  reviewer note > ")), cfg)
        if "case" in sc:
            ok = out["needs_human"] == (sc["expect"] == "human")
            rows.append((sc["case"], vid, out["reason"], "PASS" if ok else "FAIL"))
    print("\nWaiting list")
    agents.fill_waiting_list()

    print("\nTomorrow's schedule by technician")
    for row in db.query(db.SCHEDULE_SQL):
        print("  %-6s %-10s %-12s %s" % row)
    print("\nSaved extraction:", db.mongo.extractions.find_one({}, {"_id": 0, "at": 0}))
    print("\nSent to a human:")
    for doc in db.mongo.decisions.find({"needs_human": True}, {"_id": 0, "at": 0}):
        print(" ", doc)

    table = ["| Case | Visit | What the system did | Human routing check |", "|---|---|---|---|"]
    table += [f"| {c} | {v} | {r} | {p} |" for c, v, r, p in sorted(rows)]
    Path("RESULTS.md").write_text("\n".join(table) + "\n")


if __name__ == "__main__":
    main()
