"""All LangChain code: model calls, structured output and RAG. Works offline if MODEL is empty."""
import os
import re
from pathlib import Path
from typing import Literal, Optional

from langchain.chat_models import init_chat_model
from langchain_community.retrievers import BM25Retriever
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field


class Details(BaseModel):
    intent: Literal["details", "not_home", "cancel", "do_not_call", "unclear"]
    problem: Optional[str] = Field(None, description="appliance problem, in English")
    landmark: Optional[str] = None
    preferred_slot: Optional[Literal["morning", "noon", "afternoon", "evening"]] = None
    slot_certain: bool = Field(True, description="false if the customer sounds unsure")
    urgent: bool = False
    question: Optional[str] = Field(None, description="question asked by the customer")


class Answer(BaseModel):
    found: bool = Field(description="true only if the context directly answers")
    answer: str


# Safety rules run in BOTH modes, so a model mistake cannot hide these cases
URGENT = r"burning|smoke|spark|shock|gas leak|fire|jalne|dhua|धुआं|जलने|करंट"
OPT_OUT = r"(do not|don't|dont|stop) call|call mat|phone mat|कॉल मत|फोन मत"
UNSURE = r"maybe|sometime|shayad|शायद"
NOT_HOME = r"not (be )?(at )?home|ghar (pe|par) nahi|घर पर नहीं"


def model(schema):
    return init_chat_model(os.environ["MODEL"], temperature=0).with_structured_output(schema)


def rules(text: str) -> Details:
    t = text.lower()
    slots = {"morning": "morning|subah|सुबह", "noon": "noon|dopahar|दोपहर",
             "afternoon": "after lunch|afternoon", "evening": "evening|shaam|शाम"}
    slot = next((s for s, p in slots.items() if re.search(p, t)), None)
    mark = re.search(r"near ([\w ]+)|([\w ]+?) ke paas", t)
    problem = re.search(r"[^,.]*(not \w+ing|nahi kar|leak|smell|noise|kharab|खराब)[^,.]*", t)
    d = Details(intent="details", preferred_slot=slot,
                landmark=mark and (mark[1] or mark[2]).strip(),
                problem=problem and problem[0].strip(),
                question=text if "?" in text else None)
    if not (d.preferred_slot or d.landmark or d.problem or d.question):
        d.intent = "unclear"
    return d


def extract(text: str) -> Details:
    if os.getenv("MODEL"):
        prompt = ChatPromptTemplate.from_messages([
            ("system", "Extract repair visit details from a Hindi, English or Hinglish reply. "
                       "Never guess missing fields. Slots: morning 9-11, noon 11-1, "
                       "afternoon 2-4, evening 4-6."),
            ("human", "{text}")])
        d = (prompt | model(Details)).invoke({"text": text})
    else:
        d = rules(text)
    t = text.lower()
    if re.search(NOT_HOME, t):
        d.intent = "not_home"
    if re.search(OPT_OUT, t):
        d.intent = "do_not_call"
    if re.search(UNSURE, t):
        d.slot_certain = False
    d.urgent = d.urgent or bool(re.search(URGENT, t))
    return d


def words(s: str):
    stop = set("what is the a of are do i on your will how much to be there".split())
    return [w for w in re.findall(r"\w+", s.lower()) if w not in stop]


def answer_faq(question: str) -> Answer:
    lines = Path(__file__).with_name("faq.md").read_text().strip().splitlines()
    retriever = BM25Retriever.from_texts(lines, preprocess_func=words, k=3)
    docs = [d.page_content for d in retriever.invoke(question)]
    if os.getenv("MODEL"):
        prompt = ChatPromptTemplate.from_messages([
            ("system", "Answer ONLY from the context. A visit or service charge is NOT the "
                       "repair cost. If not answered, found=false.\nContext:\n{context}"),
            ("human", "{q}")])
        return (prompt | model(Answer)).invoke({"context": "\n".join(docs), "q": question})
    q = set(words(question))
    for doc in docs:  # offline: need 2+ matching words with the FAQ question
        head, _, tail = doc.partition("? ")
        if len(q & set(words(head))) >= 2:
            return Answer(found=True, answer=tail)
    return Answer(found=False, answer="")
