"""The list of talks and one talk's page: its state, name, downloads and deletion."""

import json
from io import BytesIO
from pathlib import Path
from threading import Thread

from flask import abort, jsonify, request, send_file

from transcriber.english.captions import captions_current, captions_srt
from transcriber.files.storage import stage_paths
from transcriber.files.subtitles import to_srt
from web.documents import markdown_docx, transcript_docx
from web.names import TITLE_LIMIT, clean_title, shown_title
from web.parts import ACTIVE, Part, get, post
from web.runfiles import mark_deleted
from web.steps import busy
from web.talkfiles import talk_files, transcript_view
from web.workers import STAGES, stop_worker


class Talks(Part):
    """Finished and unfinished talks, as the page lists and opens them."""

    @get("/api/jobs/<job_id>")
    def job_status(self, job_id):
        with self.lock:
            job = dict(self.site.catalogue.find_job(job_id))
            if job["status"] == "queued" and job.get("seq"):
                before = sum(
                    1 for other in self.jobs.values() if other["status"] in ACTIVE and other.get("seq", 0) < job["seq"]
                )
                # How many have to end before this one starts: with three places, one when three are before it.
                job["ahead"] = max(0, before - self.site.transcriptions.places + 1)
        # The catalogue's own fields stay on the server, so the page sees the same fields as before it existed.
        hidden = {"source", "run_dir", "txt", "json", "seq", "done", "unsettled", "auto_title", *STAGES}
        result = {k: v for k, v in job.items() if k not in hidden}
        result["run"] = Path(job["run_dir"]).name
        result["title"], result["title_from"] = shown_title(job)
        for key in STAGES:
            result[key] = self.site.steps.stage_view(job, key)
        if result["status"] == "complete":
            files = self.finished_files(job, result)
            result["text"] = files["text"]
            if job.get("json"):
                result.update(transcript_view(files, result))
        return jsonify(result)

    def finished_files(self, job: dict, state: dict) -> dict:
        """A finished talk's files for its page (talk_files). When trusted they stay in memory until the talk changes
        (views); otherwise they are read on every request, since the command line may change them."""
        if not self.trusted:
            # As before: the Gujlish is always looked for, the English and summary only once their stage is complete.
            return talk_files(
                job, {"gujlish", "captions", *(key for key in STAGES if state[key]["status"] == "complete")}
            )
        files, generation = self.site.views.get(job["run_dir"])
        if files is None:
            # The outputs as of now, after the generation: a stage that ends meanwhile then discards this load.
            with self.lock:
                made = (self.jobs.get(job["id"]) or job).get("done", ())
            files = talk_files(job, made)
            if files["cacheable"]:
                self.site.views.put(job["run_dir"], generation, files)
        return files

    @post("/api/jobs/<job_id>/delete")
    def delete_job(self, job_id):
        """Cancel or delete a run: stop whatever it is doing, then remove its files in the background."""
        running = []
        # meta_lock and edit_lock too, so no RUN_FILE write (a rename, say) or word fix is under way as the folder goes:
        # a file written after the removal began could be left behind, and a restart would find the talk again.
        with self.edit_lock, self.site.catalogue.meta_lock, self.lock:
            job = self.site.catalogue.find_job(job_id)
            del self.jobs[job_id]
            self.site.catalogue.deleted.add(job["run_dir"])
            for step in ("transcribe", *STAGES):
                self.site.steps.tasks.pop((job_id, step), None)
                started_step = job["status"] in {"loading", "transcribing"} if step == "transcribe" else busy(job, step)
                if started_step or (job_id, step) in self.site.steps.workers:
                    self.site.steps.stopping[(job_id, step)] = "delete"
                if (job_id, step) in self.site.steps.workers:
                    running.append(self.site.steps.workers[(job_id, step)])
        mark_deleted(Path(job["run_dir"]))  # before the catalogue drops it: a restart now cannot bring it back
        for worker in running:
            stop_worker(worker)
        self.site.views.forget(job["run_dir"])
        self.site.searcher.forget(job_id)
        self.site.catalogue.save_catalogue()
        Thread(target=self.site.upkeep.remove_run, args=(job, running), daemon=True).start()
        return jsonify(deleted=True)

    @post("/api/jobs/<job_id>/rename")
    def rename_job(self, job_id):
        """Give the talk a name every device shows, kept in its RUN_FILE. An empty name gives it back its automatic one:
        its summary's title, else its file name."""
        body = request.get_json(silent=True)
        title = body.get("title") if isinstance(body, dict) else None
        if not isinstance(title, str):
            return jsonify(error="Type a name for this talk."), 400
        title = clean_title(title)
        if len(title) > TITLE_LIMIT:
            return jsonify(error=f"Keep the name to {TITLE_LIMIT} characters."), 400
        with self.lock:
            job = self.site.catalogue.find_job(job_id)

        def change(meta):
            if title:
                meta["title"] = title
            else:
                meta.pop("title", None)

        if not self.site.catalogue.update_meta(job["run_dir"], change):
            with self.lock:
                if self.jobs.get(job_id) is not job:  # deleted meanwhile
                    abort(404)
            return jsonify(error="The name could not be saved just now. Try again."), 503
        with self.lock:
            shown, source = shown_title(job)
        return jsonify(title=shown, title_from=source)

    @get("/api/jobs/<job_id>/download/<kind>")
    def download(self, job_id, kind):
        with self.lock:
            job = dict(self.site.catalogue.find_job(job_id))
        if job.get("status") != "complete":
            abort(404)
        txt = Path(job["txt"])
        docx_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if kind == "txt":
            return send_file(txt, as_attachment=True, download_name=txt.name, mimetype="text/plain; charset=utf-8")
        if kind == "docx":
            return send_file(
                transcript_docx(txt.read_text(encoding="utf-8"), txt.stem),
                as_attachment=True,
                download_name=txt.with_suffix(".docx").name,
                mimetype=docx_type,
            )
        if kind in {"srt", "en-srt"} and job.get("json"):
            # Built from the timed segments, so runs saved before SRT files existed can still be exported. The English
            # uses the caption step's breaks and times while they match the current translation.
            source = Path(job["json"]) if kind == "srt" else stage_paths(Path(job["json"]))["translation_json"]
            if not source.exists():
                abort(404)
            name = source.with_suffix(".srt").name
            if kind == "en-srt" and captions_current(Path(job["json"])):
                captions = stage_paths(Path(job["json"]))["captions_json"].read_text(encoding="utf-8")
                text = captions_srt(json.loads(captions).get("captions", []))
            else:
                text = to_srt(json.loads(source.read_text(encoding="utf-8")).get("segments", []))
            return send_file(
                BytesIO(text.encode("utf-8")),
                as_attachment=True,
                download_name=name,
                mimetype="application/x-subrip; charset=utf-8",
            )
        # Gujlish, English and summary files sit next to the transcript.
        paths = stage_paths(Path(job["json"])) if job.get("json") else {}
        wanted = {
            "gujlish-txt": ("gujlish_txt", False),
            "gujlish-docx": ("gujlish_txt", True),
            "gujlish-srt": ("gujlish_srt", False),
            "en-txt": ("translation_txt", False),
            "en-docx": ("translation_txt", True),
            "summary-md": ("summary_md", False),
            "summary-docx": ("summary_md", True),
        }.get(kind)
        if not wanted or not paths.get(wanted[0]) or not paths[wanted[0]].exists():
            abort(404)
        path, as_docx = paths[wanted[0]], wanted[1]
        if not as_docx:
            mimetype = {".md": "text/markdown", ".srt": "application/x-subrip"}.get(path.suffix, "text/plain")
            return send_file(path, as_attachment=True, download_name=path.name, mimetype=f"{mimetype}; charset=utf-8")
        text = path.read_text(encoding="utf-8")
        document = markdown_docx(text, path.stem) if path.suffix == ".md" else transcript_docx(text, path.stem)
        return send_file(document, as_attachment=True, download_name=path.with_suffix(".docx").name, mimetype=docx_type)

    @get("/api/history")
    def history(self):
        """Every run, newest first, with its name and what each one is doing right now."""
        self.site.upkeep.sweep()
        fields = ("id", "name", "model", "mode", "status", "progress", "message", "duration", "size", "started")
        runs = []
        for job in self.site.catalogue.all_runs():
            with self.lock:
                entry = {key: job.get(key) for key in fields}
                entry["run"] = Path(job["run_dir"]).name
                entry["title"], entry["title_from"] = shown_title(job)
                for key in STAGES:
                    state = job.get(key) or {}
                    if state.get("status") in {"queued", "running", "error"}:
                        entry[key] = {"status": state["status"], "progress": state.get("progress")}
            if entry["status"] == "complete":
                # For the talk list's "Summary ready" / "English ready": the furthest finished step. Trusted, the
                # catalogue knows; otherwise with as few file checks as possible.
                for key in ("summary", "translation"):
                    if key in entry:  # queued, running or failed: look one step back
                        continue
                    if self.site.steps.stage_view(job, key)["status"] == "complete":
                        entry[key] = {"status": "complete", "progress": 100}
                        break
            runs.append(entry)
            if len(runs) >= 100:
                break
        return jsonify(runs)
