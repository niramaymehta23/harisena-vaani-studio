"""Sending the page's data compressed. A talk's answer is a few hundred KB of text, which took about a second to reach the
page from the server's region; compressed it is a tenth of that."""

import gzip

from flask import request

SMALLEST = 1024  # bytes: a shorter answer fits in one packet or two anyway


def compress(response):
    """Compress a JSON answer for a browser that takes it. Files and audio go as they are: they are sent in parts, and
    recordings are compressed already."""
    if response.mimetype != "application/json" or response.direct_passthrough or response.is_streamed:
        return response
    response.vary.add("Accept-Encoding")
    if request.accept_encodings["gzip"] and "Content-Encoding" not in response.headers:
        body = response.get_data()
        if len(body) >= SMALLEST:
            response.set_data(gzip.compress(body, compresslevel=6))  # its Content-Length follows
            response.headers["Content-Encoding"] = "gzip"
    return response
