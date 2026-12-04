"""The web server against hostile pages and visitors: other sites' pages, DNS rebinding, edits racing a delete, and
the folder where recordings sent in pieces wait."""

from tests.test_hosted import HostedBase

REBOUND = "http://rebind.example:8765"  # a name an attacker points at 127.0.0.1 once their page has loaded


class TestHostNames(HostedBase):
    def test_a_local_site_answers_only_to_its_own_names(self):
        client = self.app(hosted=False).test_client()
        # A page on another name that now resolves to this computer may neither read nor change anything.
        self.assertEqual(client.get("/api/history", base_url=REBOUND).status_code, 400)
        self.assertEqual(client.post("/api/uploads", base_url=REBOUND, headers={"Origin": REBOUND}).status_code, 400)
        self.assertEqual(client.get("/", base_url=REBOUND).status_code, 400)
        for base in ("http://localhost:8765", "http://127.0.0.1:8765", "http://[::1]:8765", "http://LOCALHOST"):
            with self.subTest(base):
                self.assertEqual(client.get("/api/history", base_url=base).status_code, 200)
                same = {"Origin": base.lower()}
                self.assertEqual(client.post("/api/uploads", base_url=base, headers=same).status_code, 201)
        # Another program on this computer, on another port, is another site.
        other = {"Origin": "http://localhost:9999"}
        self.assertEqual(client.post("/api/uploads", base_url="http://localhost:8765", headers=other).status_code, 403)

    def test_a_hosted_site_answers_to_any_name(self):
        client = self.app().test_client()  # Cloud Run's own address, or a domain mapped to it
        site = "https://talks.example.org"
        self.assertEqual(client.get("/api/history", base_url=site).status_code, 200)
        self.assertEqual(client.post("/api/uploads", base_url=site, headers={"Origin": site}).status_code, 201)
        other = {"Origin": "https://other.example"}
        self.assertEqual(client.post("/api/uploads", base_url=site, headers=other).status_code, 403)
