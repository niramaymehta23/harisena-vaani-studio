"""The dictionary's own list: its entries, forgetting one, and whether a correction asks first."""

from flask import abort, jsonify, request

from transcriber.speech.dictionary import forget, mode, set_mode
from transcriber.speech.dictionary import load as load_dictionary
from transcriber.speech.dictionary import save as save_dictionary
from web.parts import Part, get, post


class DictionaryPages(Part):
    """The dictionary's list."""

    @get("/api/dictionary")
    def dictionary_entries(self):
        data = load_dictionary()
        fields = ("id", "heard", "heard_gujlish", "correct", "correct_gujlish", "added")
        corrections = [
            {
                **{key: rule.get(key) for key in fields},
                "mode": mode(rule),
                "examples": len(rule.get("examples", [])),
                "rejected": len(rule.get("rejected", [])),
            }
            for rule in reversed(data["corrections"])
        ]
        return jsonify(corrections=corrections, gujlish=data["gujlish"])

    @post("/api/dictionary/forget")
    def dictionary_forget(self):
        body = request.get_json(silent=True) or {}
        with self.edit_lock:
            data = load_dictionary()
            if not forget(data, correction=body.get("correction"), gujlish=body.get("gujlish")):
                abort(404)
            save_dictionary(data)
        return jsonify(ok=True)

    @post("/api/dictionary/mode")
    def dictionary_mode(self):
        """Switch a correction between asking before each fix ("ask") and fixing without asking ("always")."""
        body = request.get_json(silent=True) or {}
        with self.edit_lock:
            data = load_dictionary()
            if not set_mode(data, str(body.get("correction", "")), str(body.get("mode", ""))):
                abort(404)
            save_dictionary(data)
        return jsonify(ok=True)
