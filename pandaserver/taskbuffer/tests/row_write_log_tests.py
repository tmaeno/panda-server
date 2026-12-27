# Description: Unit tests for the log of the statements writing rows of tasks and jobs. No database is used
import inspect
import re
import unittest
from typing import Any
from unittest import mock

from pandaserver.config import panda_config
from pandaserver.taskbuffer import WrappedCursor as cursor_module
from pandaserver.taskbuffer.db_proxy_mods.base_module import BaseModule
from pandaserver.taskbuffer.SQLDumper import SQLDumper

UPDATE_TASK = "UPDATE ATLAS_PANDA.JEDI_Tasks SET status=:status,errorDialog=:err WHERE jediTaskID=:jediTaskID "
UPDATE_JOB = "UPDATE ATLAS_PANDA.jobsActive4 SET currentPriority=:prio WHERE PandaID=:PandaID "


class FakeDriverCursor:
    def __init__(self) -> None:
        self.rowcount = 1
        self.executed: list[tuple[str, Any]] = []
        self.error: Exception | None = None

    def execute(self, sql: str, params: Any = None) -> str:
        self.executed.append((sql, params))
        if self.error is not None:
            raise self.error
        return "result"

    def executemany(self, sql: str, params: Any) -> None:
        self.executed.append((sql, params))


class FakeConnection:
    def __init__(self) -> None:
        self.driver_cursor = FakeDriverCursor()
        self.error: Exception | None = None

    def cursor(self) -> FakeDriverCursor:
        return self.driver_cursor

    def commit(self) -> None:
        if self.error is not None:
            raise self.error

    rollback = commit


class FakeVariable:
    # what the Oracle driver gives to receive a value from RETURNING INTO
    def __init__(self, value: Any) -> None:
        self.value = value

    def getvalue(self) -> Any:
        return self.value


class RowWriteLogTestBase(unittest.TestCase):
    mode = "all"

    def setUp(self) -> None:
        self.log = mock.Mock()
        for patch in (
            mock.patch.object(cursor_module, "_logger", self.log),
            mock.patch.object(cursor_module, "ROW_WRITE_LOG", self.mode),
            mock.patch.object(panda_config, "backend", "oracle"),
            mock.patch.object(panda_config, "schemaPANDA", "ATLAS_PANDA"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.conn: Any = FakeConnection()
        self.cur: Any = cursor_module.WrappedCursor(self.conn)

    def lines(self) -> list[str]:
        return [call.args[0] for call in self.log.debug.call_args_list]

    def line(self) -> str:
        lines = self.lines()
        self.assertEqual(len(lines), 1, lines)
        return lines[0]

    def proxy(self, cur: Any) -> BaseModule:
        proxy = BaseModule(mock.Mock())
        proxy.backend = "oracle"
        proxy.conn = self.conn
        proxy.cur = cur
        return proxy


class TestAllAttributes(RowWriteLogTestBase):
    def test_place_and_values(self) -> None:
        def write() -> int:
            frame = inspect.currentframe()
            assert frame is not None
            line_number = frame.f_lineno + 1
            self.cur.execute(UPDATE_TASK, {":status": "ready", ":err": None, ":jediTaskID": 12})
            return line_number

        line_number = write()
        found = re.fullmatch(
            r"row write tran=\d+-\d+-\d+ by=write:row_write_log_tests.py:(\d+) via=test_place_and_values:row_write_log_tests.py:\d+ nRow=1 left=0 (.*)",
            self.line(),
        )
        assert found is not None
        self.assertEqual(int(found.group(1)), line_number)
        # None clears the column of an update, so that it is told
        self.assertEqual(found.group(2), "{':status': 'ready', ':err': None, ':jediTaskID': 12}")

    def test_place_with_sql_dumper(self) -> None:
        SQLDumper(self.cur).execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2})
        self.assertIn(" by=my_execute:SQLDumper.py:", self.line())
        self.assertIn(" via=test_place_with_sql_dumper:row_write_log_tests.py:", self.line())

    def test_new_row(self) -> None:
        sql = "INSERT INTO ATLAS_PANDA.jobsDefined4 (PandaID,jobStatus,jobsetID) VALUES(seq.nextval,:jobStatus,:jobsetID) RETURNING PandaID INTO :newPandaID"
        for value in ([123.0], 123):
            self.log.reset_mock()
            self.cur.execute(sql, {":jobStatus": "defined", ":jobsetID": None, ":newPandaID": FakeVariable(value)})
            # None is for most columns of a new row, so that it is only counted
            self.assertTrue(self.line().endswith(" left=1 {':jobStatus': 'defined', ':newPandaID': 123}"), self.line())

    def test_one_line_per_set(self) -> None:
        self.cur.executemany(UPDATE_JOB, [{":prio": 1, ":PandaID": 2}, {":prio": 3, ":PandaID": 4}])
        lines = self.lines()
        self.assertEqual([one[one.index("{") :] for one in lines], ["{':prio': 1, ':PandaID': 2}", "{':prio': 3, ':PandaID': 4}"])
        self.assertIn(" by=test_one_line_per_set:", lines[0])

    def test_tables(self) -> None:
        for sql in (
            "DELETE FROM ATLAS_PANDA.jobsDefined4 WHERE PandaID=:PandaID",
            "INSERT INTO ATLAS_PANDAARCH.jobsArchived (PandaID) VALUES(:PandaID)",
            "/* a comment */ update\n  ATLAS_PANDA.jobsArchived4 set jobStatus=:s where PandaID=:PandaID",
        ):
            self.log.reset_mock()
            self.cur.execute(sql, {":PandaID": 1})
            self.line()
        self.log.reset_mock()
        for sql in (
            "SELECT status FROM ATLAS_PANDA.JEDI_Tasks WHERE jediTaskID=:PandaID FOR UPDATE",
            "UPDATE ATLAS_PANDA.JEDI_Datasets SET status=:s WHERE jediTaskID IN (SELECT jediTaskID FROM ATLAS_PANDA.JEDI_Tasks)",
            "INSERT INTO ATLAS_PANDA.jobs_StatusLog (PandaID) VALUES(:PandaID)",
        ):
            self.cur.execute(sql, {":PandaID": 1})
        self.assertEqual(self.lines(), [])

    def test_the_statement_is_not_affected(self) -> None:
        values = {":prio": None, ":PandaID": 2}
        self.assertEqual(self.cur.execute(UPDATE_JOB, values), "result")
        self.assertEqual(self.conn.driver_cursor.executed, [(UPDATE_JOB, {":prio": None, ":PandaID": 2})])
        self.assertIs(self.conn.driver_cursor.executed[0][1], values)

    def test_failed_statement_is_not_told(self) -> None:
        self.conn.driver_cursor.error = RuntimeError("ORA-00001")
        with self.assertRaisesRegex(RuntimeError, "ORA-00001"):
            self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2})
        self.assertEqual(self.lines(), [])

    def test_failure_to_log_is_not_a_failure_of_the_statement(self) -> None:
        self.log.debug.side_effect = OSError("no space left")
        self.assertEqual(self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2}), "result")
        self.assertTrue(self.proxy(self.cur)._commit())
        self.assertEqual(self.log.error.call_count, 2)
        self.assertIsNone(self.cur.transaction_in_log)

    def test_failure_to_log_the_failure(self) -> None:
        # nothing can be logged at all
        self.log.debug.side_effect = self.log.error.side_effect = OSError("no space left")
        proxy: Any = self.proxy(self.cur)
        self.assertEqual(self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2}), "result")
        self.cur.executemany(UPDATE_JOB, [{":prio": 1, ":PandaID": 2}])
        proxy._log_stream.debug.side_effect = OSError("no space left")
        self.assertTrue(proxy._commit())
        self.assertEqual(proxy._log_stream.debug.call_count, 1)
        self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2})
        # the first message of _rollback is not about the row writes, and is logged
        proxy._log_stream.debug.side_effect = [None, OSError("no space left"), None]
        self.assertTrue(proxy._rollback())
        self.assertEqual(proxy._log_stream.debug.call_count, 4)
        self.assertIsNone(self.cur.transaction_in_log)


class TestTransactionEnd(RowWriteLogTestBase):
    def names(self) -> list[str]:
        return [str(found.group(1)) for one in self.lines() if (found := re.search(r" tran=(\S+)", one)) is not None]

    def write(self) -> None:
        self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2})

    def test_commit_and_rollback(self) -> None:
        for cur in (self.cur, SQLDumper(self.cur)):
            proxy = self.proxy(cur)
            self.log.reset_mock()
            self.write()
            self.write()
            self.assertTrue(proxy._commit())
            self.write()
            self.assertTrue(proxy._rollback())
            lines, names = self.lines(), self.names()
            self.assertEqual(names[:3], [names[0]] * 3)
            self.assertEqual(names[3:], [names[3]] * 2)
            self.assertNotEqual(names[0], names[3])
            self.assertEqual(lines[2], f"row write end tran={names[0]} how=commit")
            self.assertEqual(lines[4], f"row write end tran={names[3]} how=rollback")

    def test_nothing_written(self) -> None:
        proxy = self.proxy(self.cur)
        self.cur.execute("SELECT 1 FROM dual")
        self.assertTrue(proxy._commit())
        self.assertTrue(proxy._rollback())
        self.assertEqual(self.lines(), [])

    def test_database_error(self) -> None:
        proxy = self.proxy(self.cur)
        self.conn.error = RuntimeError("DPY-4011: connection closed")
        for end in (proxy._commit, proxy._rollback):
            self.log.reset_mock()
            self.write()
            self.assertFalse(end())
            self.assertEqual(self.lines()[1], f"row write end tran={self.names()[0]} how=unknown")

    def test_reconnected_after_rollback(self) -> None:
        # the error being handled by the caller still decides whether to connect again
        proxy = self.proxy(self.cur)
        with mock.patch.object(proxy, "connect") as connect:
            for message, n_calls in (("ORA-00001: unique constraint", 0), ("ORA-03113: end-of-file", 1)):
                try:
                    self.write()
                    raise RuntimeError(message)
                except RuntimeError:
                    proxy._rollback()
                self.assertEqual(connect.call_count, n_calls)

    def test_without_cursor(self) -> None:
        proxy = BaseModule(mock.Mock())
        self.assertFalse(proxy._commit())
        self.assertFalse(proxy._rollback())


class TestOnlyStatus(RowWriteLogTestBase):
    mode = "status"

    def test_only_status_and_id(self) -> None:
        self.cur.execute(UPDATE_TASK, {":status": "ready", ":err": "why", ":jediTaskID": 12})
        self.assertTrue(self.line().endswith(" left=1 {':status': 'ready', ':jediTaskID': 12}"), self.line())
        self.log.reset_mock()
        self.cur.execute(UPDATE_JOB, {":prio": 1, ":PandaID": 2})
        self.assertEqual(self.lines(), [])


class TestOff(RowWriteLogTestBase):
    mode = "off"

    def test_nothing(self) -> None:
        self.cur.execute(UPDATE_TASK, {":status": "ready", ":err": None, ":jediTaskID": 12})
        self.assertTrue(self.proxy(self.cur)._commit())
        self.assertEqual(self.lines(), [])


if __name__ == "__main__":
    unittest.main()
