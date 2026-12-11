import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server  # noqa: E402

A, B, C = "a" * 32, "b" * 32, "c" * 32


class Quiet(server.Handler):
    def log_message(self, *args):
        pass


class SnackExchangeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        server.DB_PATH = str(Path(cls.tmp.name) / "test.db")
        server.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def call(self, path, token=None, body=None):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.httpd.server_port}{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"X-Player-Token": token} if token else {},
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def setUp(self):
        self.room = "/api/rooms/" + self.call("/api/rooms", body={})[1]["id"]
        self.a = self.join(A, "Маша")[1]["you"]
        self.b = self.join(B, "Tom")[1]["you"]

    def join(self, token, name):
        return self.call(self.room + "/join", token, {"name": name})

    def propose(self, token=A, give="apple", want="popcorn"):
        return self.call(self.room + "/propose", token, {"give": give, "want": want})

    def offer(self, **kwargs):
        status, state = self.propose(**kwargs)
        self.assertEqual(status, 200)
        return state["offers"][-1]["id"]

    def answer(self, offer_id, accept, token=B):
        return self.call(self.room + "/answer", token, {"id": offer_id, "accept": accept})

    def replace(self, old, new, token=A):
        return self.call(self.room + "/replace", token, {"old": old, "new": new})

    def snacks(self):
        return {m["name"]: m["snacks"] for m in self.call(self.room)[1]["members"]}

    def all_snacks(self):
        return sorted(s for names in self.snacks().values() for s in names)

    def test_accept_swaps_each_snack_exactly_once(self):
        before = self.all_snacks()
        self.assertEqual(self.answer(self.offer(), True)[0], 200)
        self.assertCountEqual(self.snacks()["Маша"], ["popcorn", "banana", "cookie"])
        self.assertCountEqual(self.snacks()["Tom"], ["apple", "pretzel", "chocolate"])
        self.assertEqual(self.all_snacks(), before)

    def test_double_accept_does_not_swap_back(self):
        offer_id = self.offer()
        results = []
        threads = [
            threading.Thread(target=lambda: results.append(self.answer(offer_id, True)[0]))
            for _ in range(8)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), [200] + [409] * 7)
        self.assertIn("apple", self.snacks()["Tom"])

    def test_third_person_and_stale_offers(self):
        self.assertEqual(self.join(C, "Ann")[0], 200)
        self.assertEqual(len(set(self.all_snacks())), 9)
        first = self.offer()
        second = self.offer(token=C, give=self.snacks()["Ann"][0], want="popcorn")
        self.assertEqual(self.answer(first, True, token=C)[0], 403)
        self.assertEqual(self.answer(first, True)[0], 200)
        # popcorn moved, so Ann's offer for it is closed
        self.assertEqual(self.answer(second, True)[0], 409)
        self.assertEqual(len(set(self.all_snacks())), 9)

    def test_decline_and_cancel(self):
        before = self.snacks()
        self.assertEqual(self.answer(self.offer(), False)[0], 200)
        offer_id = self.offer()
        self.assertEqual(self.propose()[0], 409)  # one open offer each
        self.assertEqual(self.answer(offer_id, True, token=A)[0], 403)
        self.assertEqual(self.answer(offer_id, False, token=A)[0], 200)
        self.assertEqual(self.snacks(), before)

    def test_own_snacks(self):
        self.assertEqual(self.replace("banana", "  Медовик   домашний ")[0], 200)
        self.assertEqual(self.replace("cookie", "MANGO")[0], 200)
        self.assertEqual(self.snacks()["Маша"], ["apple", "Медовик домашний", "mango"])
        self.assertEqual(self.replace("apple", "Popcorn")[0], 409)
        self.assertEqual(self.replace("popcorn", "kiwi")[0], 409)
        self.assertEqual(self.replace("apple", "x" * 31)[0], 400)
        self.answer(self.offer(), True)
        self.assertEqual(self.replace("mango", "kiwi")[0], 409)

    def test_names_and_access(self):
        self.assertEqual(self.join(C, "tom")[0], 409)
        self.assertEqual(self.join(C, "  ")[0], 400)
        self.assertEqual(self.propose(token=C)[0], 403)
        self.assertEqual(self.propose(want="banana")[0], 409)  # my own snack
        self.assertEqual(self.join(A, "Мария")[0], 200)
        self.assertIn("Мария", self.snacks())
        self.assertEqual(self.call("/api/rooms/nope")[0], 404)

    def test_room_limit(self):
        for i in range(6):
            self.assertEqual(self.join(f"{i}" * 32, f"p{i}")[0], 200)
        self.assertEqual(len(set(self.all_snacks())), 24)
        self.assertEqual(self.join("f" * 32, "late")[0], 409)


if __name__ == "__main__":
    unittest.main()
