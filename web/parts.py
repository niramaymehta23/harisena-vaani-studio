"""What the site's parts have in common: the state they share, and the marks that say which address a method answers."""

import re

HEX_ID = re.compile(r"[0-9a-f]{32}")
ACTIVE = {"queued", "loading", "transcribing"}


def route(rule: str, **options):
    """Mark a part's method as answering `rule` (Flask's, such as "/api/jobs/<job_id>"). Part.add_routes adds it."""

    def mark(method):
        method.rules = [*getattr(method, "rules", []), (rule, options)]
        return method

    return mark


def get(rule: str):
    return route(rule, methods=["GET"])


def post(rule: str):
    return route(rule, methods=["POST"])


def put(rule: str):
    return route(rule, methods=["PUT"])


def delete(rule: str):
    return route(rule, methods=["DELETE"])


class Part:
    """One part of the site (web/site.py). The talks, their lock and the settings are the site's and the same for every
    part; the rest is held by the part it belongs to. The parts reach each other through `site`, and some change what
    another holds: the steps' `tasks`, `stopping` and `workers` and the catalogue's `deleted`, always while holding `lock`.

    Locks are taken in this order: `edit_lock`, the catalogue's `meta_lock`, then `lock`."""

    def __init__(self, site):
        self.site = site
        self.settings = site.settings
        self.gpu_jobs = site.gpu_jobs
        self.trusted = site.trusted
        self.jobs = site.jobs
        self.lock = site.lock
        self.edit_lock = site.edit_lock

    def add_routes(self, app) -> None:
        for name, method in vars(type(self)).items():
            for rule, options in getattr(method, "rules", []):
                app.add_url_rule(rule, view_func=getattr(self, name), **options)
