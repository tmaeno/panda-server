"""
Tables the async db_read requests may read.

This list is the allowlist itself: a table that is not here cannot be read, whatever the
request says, so it is meant to be reviewed by hand whenever it changes. The first list
takes the tables the code reads most often, counted over the places in the code that read
the database, leaving out users (it holds DNs and mail addresses); filesTable_ARCH and
CONFIG were added for the coverage they bring, and jobs_StatusLog and TASKS_STATUSLOG
after them. TASKS_COMMANDLOG came with GET /v1/task/get_command_history, for the commands
that change a task without a status change; it holds the requester as the compact user
name, as JEDI_Tasks does, not the DN. worker_node and cpu_benchmarks came for the core power
that getScoutJobData_JEDI takes for cpuTime before the one of schedconfig, and
CARBON_REGION_EMISSIONS for the gCO2 of a job; the last keeps its rows for 10 days.
PRODSYS_COMM holds the last command registered for JEDI for a task, at most one row a task,
which tells why the task does or does not move on. The row stays once JEDI has looked at it:
COMM_CMD is the bare command until then, and "<command>ing" or "<command> failed" after it.
The comment panda writes there has the compact user name too.
Secrets and proxykey are never to be listed.

GET /v1/job/get_status_history and GET /v1/task/get_status_history read the status logs
too. The first widens its window by STATUS_HISTORY_CLOCK_SLACK (api/v1/job_api.py) and to
whole days, while a db_read takes a window as given: jobs_StatusLog is written with the
database clock and creationTime with the clock of a server, so a window that starts at a
creationTime may miss the first rows of a job by the skew between the two.
"""

from dataclasses import dataclass

from pandaserver.config import panda_config


@dataclass(frozen=True)
class AllowedTable:
    # name a request uses, matched without regard to case
    name: str
    # attribute of panda_config holding the schema the table is in
    schema_attribute: str

    @property
    def owner(self) -> str:
        owner: str = getattr(panda_config, self.schema_attribute)
        return owner


_TABLES = (
    AllowedTable("JEDI_Datasets", "schemaJEDI"),
    AllowedTable("JEDI_Tasks", "schemaJEDI"),
    AllowedTable("jobsActive4", "schemaPANDA"),
    AllowedTable("JEDI_Dataset_Contents", "schemaJEDI"),
    AllowedTable("filesTable4", "schemaPANDA"),
    AllowedTable("jobsDefined4", "schemaPANDA"),
    AllowedTable("JEDI_AUX_Status_MinTaskID", "schemaJEDI"),
    AllowedTable("JEDI_Events", "schemaJEDI"),
    AllowedTable("jobsArchived4", "schemaPANDA"),
    AllowedTable("SCHEDCONFIG_JSON", "schemaPANDA"),
    AllowedTable("jobsArchived", "schemaPANDAARCH"),
    AllowedTable("T_TASK", "schemaDEFT"),
    AllowedTable("JEDI_Work_Queue", "schemaJEDI"),
    AllowedTable("JOBS_SHARE_STATS", "schemaPANDA"),
    AllowedTable("SiteData", "schemaMETA"),
    AllowedTable("data_carousel_requests", "schemaJEDI"),
    AllowedTable("jobParamsTable", "schemaPANDA"),
    AllowedTable("Datasets", "schemaPANDA"),
    AllowedTable("data_carousel_relations", "schemaJEDI"),
    AllowedTable("filesTable_ARCH", "schemaPANDAARCH"),
    AllowedTable("CONFIG", "schemaPANDA"),
    AllowedTable("jobs_StatusLog", "schemaPANDA"),
    AllowedTable("TASKS_STATUSLOG", "schemaJEDI"),
    AllowedTable("TASKS_COMMANDLOG", "schemaJEDI"),
    AllowedTable("worker_node", "schemaPANDA"),
    AllowedTable("cpu_benchmarks", "schemaPANDA"),
    AllowedTable("CARBON_REGION_EMISSIONS", "schemaPANDA"),
    AllowedTable("PRODSYS_COMM", "schemaDEFT"),
)

ALLOWED_TABLES: dict[str, AllowedTable] = {table.name.lower(): table for table in _TABLES}


def get_allowed_table(name: str) -> AllowedTable | None:
    """
    Get a table of the allowlist.

    Args:
        name(str): the name a request gives, in any case

    Returns:
        AllowedTable or None: the table, or None when it is not allowed
    """
    return ALLOWED_TABLES.get(name.lower())
