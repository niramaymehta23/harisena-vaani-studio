"""Search across all talks and questions answered from them (web/search)."""

from pathlib import Path

from flask import jsonify, request

from transcriber.english.llm import LLMError
from web.names import shown_title
from web.parts import Part, get, post
from web.search import service as search_service
from web.search.gemini import Embedder
from web.search.gemini import answer as answer_question

SEARCH_LIMIT = 500  # characters in a search or a question


def search_names(job: dict) -> dict:
    return {"given": job.get("title") or "", "auto": job.get("auto_title") or "", "file": job.get("name") or ""}


class Searching(Part):
    """Search and questions."""

    def __init__(self, site, embedder=None, answer_llm=None):
        """`embedder` and `answer_llm` stand in for Gemini (tests); otherwise Gemini is used where allowed."""
        super().__init__(site)
        self.embedder, self.answer_llm = embedder, answer_llm

    def index(self) -> search_service.SearchService:
        """The search index of this site's talks. Its hooks only queue work: a worker thread reads the files."""
        embedder = self.embedder
        return search_service.SearchService(
            folder=self.site.catalogue.transcripts.parent / ".search",  # beside the transcripts, in the same storage
            talks=self.search_talks,
            names=self.search_talk_names,
            read=self.search_read,
            stamp=self.search_stamp,
            embedder=embedder if embedder is not None else Embedder(),
            meaning=(lambda: True) if embedder is not None else (lambda: self.site.steps.gemini_ready()),
            trusted=self.trusted,
        )

    def search_job(self, talk: str) -> dict | None:
        """A copy of the record of a talk with a transcript, or None. (Its status is not asked: a transcript is taken
        in before its run is marked complete.)"""
        with self.lock:
            job = self.jobs.get(talk)
            return dict(job) if job and job.get("json") else None

    def search_talks(self) -> dict:
        finished = [job for job in self.site.catalogue.all_runs() if job.get("json")]
        with self.lock:
            return {job["id"]: search_names(job) for job in finished}

    def search_talk_names(self, talk: str) -> dict | None:
        job = self.search_job(talk)
        return search_names(job) if job else None

    def search_read(self, talk: str):
        job = self.search_job(talk)
        return search_service.read_talk(Path(job["json"]), search_names(job)) if job else None

    def search_stamp(self, talk: str) -> str | None:
        job = self.search_job(talk)
        return search_service.talk_stamp(Path(job["json"])) if job else None

    @get("/api/search")
    def search_endpoint(self):
        """Talks matching the words typed, best first, each with its best moments. `live=1` while typing (the last
        word may be unfinished); `meaning=1` also searches by meaning where Gemini is available. Reads no files."""
        query = request.args.get("q", "")
        if len(query) > SEARCH_LIMIT:
            return jsonify(error=f"Keep the search to {SEARCH_LIMIT} characters."), 400
        found = self.site.searcher.search(
            query, live=request.args.get("live") == "1", meaning=request.args.get("meaning") == "1"
        )
        talks = []
        with self.lock:
            for talk in found["talks"]:
                job = self.jobs.get(talk["talk"])
                if not job or not job.get("json"):
                    continue  # deleted meanwhile
                title, title_from = shown_title(job)
                hits = [
                    {
                        **hit,
                        "time": search_service.clock(hit["start"]),
                        "link": search_service.link(job["id"], hit["start"]),
                    }
                    for hit in talk["hits"]
                ]
                talks.append({
                    "id": job["id"], "title": title, "title_from": title_from, "name": job.get("name"),
                    "duration": job.get("duration"), "started": job.get("started"), "name_hit": talk["name_hit"],
                    "more": talk["more"], "hits": hits,
                })  # fmt: skip
        return jsonify(
            state=found["state"],
            meaning=found["meaning"],
            indexing=found["indexing"],
            total=found["total"],
            talks=talks,
        )

    def answers_ready(self) -> bool:
        return self.answer_llm is not None or self.site.steps.gemini_ready()

    @post("/api/ask")
    def ask_endpoint(self):
        """Answer a question from the talks: the passages that best match it are sent to Gemini, which answers from
        them alone and cites them; each citation links to its talk and moment."""
        body = request.get_json(silent=True)
        question = body.get("question") if isinstance(body, dict) else None
        question = " ".join(question.split()) if isinstance(question, str) else ""
        if not question:
            return jsonify(error="Type a question."), 400
        if len(question) > SEARCH_LIMIT:
            return jsonify(error=f"Keep the question to {SEARCH_LIMIT} characters."), 400
        if not self.answers_ready():
            if self.settings.hosted:
                return jsonify(error="Questions are not enabled on this site."), 400
            return jsonify(error="Set GEMINI_API_KEY in the terminal before starting the app (see the README)."), 400
        passages = self.site.searcher.retrieve(question)
        if passages is None:
            return jsonify(error="Search is still starting. Try again in a moment."), 503
        sources = []
        with self.lock:
            for passage in passages:
                job = self.jobs.get(passage["talk"])
                if job:
                    title = shown_title(job)[0]
                    sources.append({
                        **passage, "n": len(sources) + 1, "title": title, "file": job.get("name"),
                        "name": title or job.get("name") or "", "time": search_service.clock(passage["start"]),
                    })  # fmt: skip
        if not sources:
            return jsonify(answer="Nothing in the talks seems to answer this.", citations=[], model=None, consulted=0)
        try:
            result = answer_question(question, sources, make_llm=self.answer_llm)
        except LLMError as error:
            print(f"Could not answer a question ({error}).", flush=True)
            return jsonify(error="Gemini could not answer just now. Try again in a moment."), 502
        numbered = {source["n"]: source for source in sources}
        citations = [
            {
                "n": n, "id": source["talk"], "title": source["title"], "name": source["file"], "kind": source["kind"],
                "label": source["label"], "time": search_service.clock(start), "start": start, "seg": seg,
                "link": search_service.link(source["talk"], start),
            }
            for n in result["cited"]
            for source in [numbered[n]]
            # the line the answer's quote from it is in, or else the start of its passage
            for seg, start in [result.get("moments", {}).get(n, (source["seg"], source["start"]))]
        ]  # fmt: skip
        return jsonify(answer=result["answer"], citations=citations, model=result["model"], consulted=len(sources))
