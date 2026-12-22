"""Unit tests for tzprobe's scoring logic (no tz data needed)."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import tzprobe

def answers(upto):
    """A fake consumer that knows every rule change up to release `upto`."""
    table = {(c[1], c[2]): (c[3] if c[0] <= upto else c[4]) for c in tzprobe.CANARIES}
    return lambda z, t: table[(z, t.strftime("%Y-%m-%dT%H:%M:%SZ"))]

class Score(unittest.TestCase):
    def test_up_to_date(self):
        r = tzprobe.score("x", "s", "v", answers(tzprobe.LATEST))
        self.assertTrue(r["up_to_date"]); self.assertEqual(r["behaves_like"], tzprobe.LATEST)

    def test_stale_behaves_like(self):
        r = tzprobe.score("x", "s", "v", answers("2026e"))
        self.assertFalse(r["up_to_date"]); self.assertEqual(r["behaves_like"], "2026e")
        self.assertTrue(any("America/Havana" in w for w in r["wrong"]))

    def test_query_errors(self):
        def boom(z, t): raise KeyError(z)
        self.assertIn("error", tzprobe.score("x", "s", "v", boom))

    def test_canaries_well_formed(self):
        for rel, zone, t, new, old in tzprobe.CANARIES:
            self.assertRegex(rel, r"^\d{4}[a-z]$"); self.assertNotEqual(new, old)
            tzprobe.utc(t)

if __name__ == "__main__": unittest.main()



class OnlyFilter(unittest.TestCase):
    def test_only_filter(self):
        res = [{"consumer": "python zoneinfo"}, {"consumer": "pandas"}, {"consumer": "node v22 (Intl)"}]
        old = sys.argv
        try:
            sys.argv = ["tzprobe", "--only", "ZoneInfo,node"]
            self.assertEqual([r["consumer"] for r in tzprobe.only_filter(res)], ["python zoneinfo", "node v22 (Intl)"])
            sys.argv = ["tzprobe"]
            self.assertEqual(tzprobe.only_filter(res), res)
        finally:
            sys.argv = old
