"""Unit tests: python3 -m unittest test_tenant_db_query (from scripts/)."""
import csv
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import tenant_db_query as m  # noqa: E402

CLUSTER = {"sjc1": ["c4-sjc1"], "qa01": ["stork-qa01-mp-npe-iad0-nc1"]}


def profile(mp):
    return "default" if mp == "qa01" else "prod"


HDR = "tenantid\tname\tui_hostname\tcountry\tMP\n"
GOOD_SQL = "SELECT var_name, var_value FROM global_vars WHERE var_name = 'update_mode';"


class TestParser(unittest.TestCase):
    def test_tab_list(self):
        ts, errs = m.parse_tenants(HDR + "11166\tTernium\tternium.goskope.com\tAR\tSJC1\n"
                                   "9000\tInghams Enterprises Pty Ltd\tinghams.goskope.com\tAU\tSJC1\n")
        self.assertEqual(errs, [])
        self.assertEqual([(t.mp, t.tenantid, t.db) for t in ts],
                         [("sjc1", "11166", "tenant11166db"), ("sjc1", "9000", "tenant9000db")])
        self.assertEqual(ts[1].name, "Inghams Enterprises Pty Ltd")

    def test_single_space_fallback(self):
        ts, errs = m.parse_tenants("tenantid name ui_hostname country MP\n"
                                   "9000 Inghams Enterprises Pty Ltd inghams.goskope.com AU SJC1\n")
        self.assertEqual(errs, [])
        self.assertEqual((ts[0].name, ts[0].ui_hostname, ts[0].mp),
                         ("Inghams Enterprises Pty Ltd", "inghams.goskope.com", "sjc1"))

    def test_multispace_and_case_insensitive_header(self):
        ts, errs = m.parse_tenants("TenantID   Name   mp\n42   Acme Corp   QA01\n")
        self.assertEqual(errs, [])
        self.assertEqual((ts[0].tenantid, ts[0].name, ts[0].mp), ("42", "Acme Corp", "qa01"))

    def test_non_numeric_id_blocks(self):
        p = m.build_plan(HDR + "abc\tX\tx.com\tUS\tSJC1\n", GOOD_SQL, CLUSTER, profile, 200)
        self.assertTrue(any("'abc' is not numeric" in e for e in p.errors))

    def test_missing_header_col(self):
        _, errs = m.parse_tenants("tenantid\tname\n1\tx\n")
        self.assertIn("missing required column 'mp'", errs[0])


class TestPlan(unittest.TestCase):
    def test_known_mp(self):
        p = m.build_plan(HDR + "1\tA\ta.com\tUS\tSJC1\n", GOOD_SQL, CLUSTER, profile, 200)
        self.assertEqual(p.errors, [])
        self.assertEqual((p.clusters["sjc1"], p.profiles["sjc1"]), ("c4-sjc1", "prod"))

    def test_unknown_mp_blocks(self):
        p = m.build_plan(HDR + "1\tA\ta.com\tUS\tXYZ9\n2\tB\tb.com\tUS\txyz9\n", GOOD_SQL, CLUSTER, profile, 200)
        self.assertIn("Unknown MP: xyz9 (tenants 1, 2)", p.errors)

    def test_over_max_tenants(self):
        rows = "".join(f"{i}\tT\tt.com\tUS\tQA01\n" for i in range(1, 251))
        p = m.build_plan(HDR + rows, GOOD_SQL, CLUSTER, profile, 200)
        self.assertIn("tenant count 250 exceeds max 200", p.errors)

    def test_summary_lists_all_errors_and_prod_warning(self):
        p = m.build_plan(HDR + "1\tA\ta.com\tUS\tSJC1\nabc\tB\tb\tUS\tXYZ9\n", "UPDATE t SET a=1",
                         CLUSTER, profile, 200)
        out = m.render_summary(p, Path("/tmp/x"), 10000, 120)
        self.assertIn("PRODUCTION MPs: sjc1", out)
        self.assertIn("BLOCKING ERRORS", out)
        self.assertIn("not numeric", out)
        self.assertIn("SQL not read-only", out)

    def test_missing_feature_flag(self):
        old = m.FEATURE_FLAG_DIR
        m.FEATURE_FLAG_DIR = Path("/nonexistent/flags")
        try:
            with self.assertRaises(m.SetupError) as cm:
                m.load_cluster_map()
            self.assertIn("/nonexistent/flags/feature_flag.py", str(cm.exception))
        finally:
            m.FEATURE_FLAG_DIR = old


class TestSqlValidator(unittest.TestCase):
    def ok(self, sql):
        self.assertEqual(m.validate_sql(sql), [], sql)

    def bad(self, sql, frag):
        errs = m.validate_sql(sql)
        self.assertTrue(any(frag in e for e in errs), f"{sql!r} -> {errs}")

    def test_accept(self):
        self.ok(GOOD_SQL)
        self.ok("SELECT update_time FROM t")
        self.ok("show tables")
        self.ok("DESC global_vars")
        self.ok("WITH x AS (SELECT 1) SELECT * FROM x")
        self.ok("SELECT 'a; DROP TABLE x' AS s")
        self.ok("SELECT `update` FROM t -- delete me\n")
        self.ok("SELECT 1 /* insert */ # set\n")
        self.ok("SELECT 'it''s', \"q\\\"x\"")

    def test_reject(self):
        self.bad("UPDATE global_vars SET var_value='1'", "SQL not read-only")
        self.bad("SELECT 1; DELETE FROM users", "multiple statements")
        self.bad("SELECT * FROM t INTO OUTFILE '/tmp/x'", "INTO")
        self.bad("SELECT a INTO @v FROM t", "INTO")
        self.bad("SELECT * FROM t FOR UPDATE", "UPDATE")
        self.bad("use tenant1db", "first keyword")
        self.bad("SELECT 1 /*!50000 , (DROP) */", "executable")
        self.bad("SELECT 1 \\! ls", "backslash")
        self.bad("SELECT 'unterminated", "unterminated")
        self.bad("   ", "empty")


FAKE_KUBECTL = r'''#!/bin/bash
# fake kubectl: get pods -> pod; exec -> canned output keyed by db arg
if [ "$1" = "get" ]; then
  [ "$KUBECONFIG" = "$HOME/.nsk/dead.yaml" ] && exit 1
  printf 'ns1,webui-abc'; exit 0
fi
# exec -n ns pod -- bash -c SCRIPT _ db sql maxrows
db="${10}"
case "$db" in
  tenant1db) printf 'a\tb\nx\\ty\tNULL\nline\\nbreak\t\xff\xfe\n' ;;
  tenant2db) ;;
  tenant3db) echo 'Defaulted container "webui" out of: webui, webui-config (init)' >&2; echo "ERROR 1049 (42000): Unknown database 'tenant3db'" >&2; exit 1 ;;
  tenant4db) printf 'zzz\n1\n' ;;
  tenant5db) printf 'a\tb\n1\t2\n3\t4\n' ;;
  tenant6db) sleep 5 ;;
esac
'''


class TestRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        bin_ = d / "bin"
        bin_.mkdir()
        k = bin_ / "kubectl"
        k.write_text(FAKE_KUBECTL)
        k.chmod(k.stat().st_mode | stat.S_IEXEC)
        n = bin_ / "nsk"
        n.write_text("#!/bin/bash\nexit 0\n")
        n.chmod(n.stat().st_mode | stat.S_IEXEC)
        self.env = {"PATH": f"{bin_}:{os.environ['PATH']}", "HOME": str(d)}
        self.old = {k: os.environ.get(k) for k in self.env}
        os.environ.update(self.env)
        self.out_root = d / "runs"
        self.tfile = d / "t.tsv"

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _run(self, rows, cluster=None, max_rows=10000, timeout=10):
        self.tfile.write_text(HDR + rows)
        cmap = cluster or {"qa01": ["live"], "dead": ["dead"]}
        p = m.build_plan(self.tfile.read_text(), "SELECT a, b FROM t", cmap, lambda mp: "default", 200)
        self.assertEqual(p.errors, [])
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            rc = m.do_run(p, self.tfile, self.out_root, max_rows, timeout)
        finally:
            sys.stdout = old
        run_dir = next(d for d in self.out_root.iterdir() if d.is_dir())
        return rc, run_dir, buf.getvalue()

    def test_mixed_outcomes(self):
        rc, d, out = self._run("1\tAcme, Inc\ta\tUS\tQA01\n2\tB\tb\tUS\tQA01\n3\tC\tc\tUS\tQA01\n"
                               "4\tD\td\tUS\tQA01\n7\tE\te\tUS\tDEAD\n")
        self.assertEqual(rc, 0)
        rows = list(csv.reader(io.StringIO((d / "results.csv").read_text(encoding="utf-8"), newline="")))
        self.assertEqual(rows[0], ["mp", "tenantid", "name", "tenant_db", "a", "b"])
        self.assertEqual(rows[1], ["qa01", "1", "Acme, Inc", "tenant1db", "x\ty", ""])
        self.assertEqual(rows[2][4], "line\nbreak")
        self.assertIn("�", rows[2][5])
        self.assertEqual(len(rows), 3)
        rep = (d / "report.md").read_text()
        self.assertIn("| 1 | tenant1db | Acme, Inc | ok (2) | 2 | non-UTF8 bytes replaced |", rep)
        self.assertIn("| 2 | tenant2db | B | empty |", rep)
        self.assertIn("Unknown database 'tenant3db'", rep)
        self.assertIn("column mismatch (zzz)", rep)
        self.assertIn("tenant7db): MP unreachable", rep)
        self.assertIn("customer data", rep)
        for f in ("tenants.tsv", "query.sql"):
            self.assertTrue((d / f).exists())
        log = (self.out_root / "audit.log").read_text()
        self.assertIn("ok=1 empty=1 error=3", log)
        self.assertIn("sql_sha256=", log)

    def test_truncation_and_timeout(self):
        _, d, _ = self._run("5\tA\ta\tUS\tQA01\n6\tB\tb\tUS\tQA01\n", max_rows=2, timeout=1)
        rep = (d / "report.md").read_text()
        self.assertIn("ok (truncated at 2)", rep)
        self.assertIn("timeout after 1s", rep)

    def test_refuse_on_errors_audited(self):
        self.tfile.write_text(HDR + "1\tA\ta\tUS\tQA01\n")
        p = m.build_plan(self.tfile.read_text(), "DELETE FROM t", {"qa01": ["x"]}, lambda mp: "default", 200)
        old = sys.stderr
        sys.stderr = io.StringIO()
        try:
            rc = m.do_run(p, self.tfile, self.out_root, 10, 10)
        finally:
            sys.stderr = old
        self.assertEqual(rc, 2)
        self.assertEqual([x.name for x in self.out_root.iterdir()], ["audit.log"])
        self.assertIn("status=refused", (self.out_root / "audit.log").read_text())

    def test_argv_has_no_credentials(self):
        argv = m.kubectl_argv("ns", "pod", "tenant1db", "SELECT 1", 5)
        self.assertEqual(argv[:9], ["kubectl", "exec", "-n", "ns", "pod", "--", "bash", "-c", m.POD_SCRIPT])
        self.assertEqual(argv[9:], ["_", "tenant1db", "SELECT 1", "5"])
        self.assertNotIn("-p", " ".join(argv[9:]))
        self.assertIn("MYSQL_PWD", m.POD_SCRIPT)
        self.assertNotIn(" -p", m.POD_SCRIPT)


if __name__ == "__main__":
    unittest.main()
