"""Scheduler-Exporte (Control-M, IBM Workload Scheduler, Automic): Jobs, Zeitpläne, Abhängigkeiten, JCL-Bezug."""

from core.language_detection import detect_language
from scheduler.detect import sniff_format
from scheduler.parse import parse_scheduler_file

CONTROLM_XML = """<?xml version="1.0" encoding="ISO-8859-1"?>
<!DOCTYPE DEFTABLE SYSTEM "deftable.dtd">
<DEFTABLE>
  <SMART_FOLDER DATACENTER="PRODDC" FOLDER_NAME="PAYROLL" FOLDER_DSN="PROD.SCHED.LIB">
    <RULE_BASED_CALENDAR NAME="WORKDAYS"/>
    <JOB JOBNAME="PAY010" MEMNAME="PAY010" MEMLIB="PROD.JCL" TASKTYPE="Job"
         APPLICATION="PAY" DESCRIPTION="Gehaltsdaten einlesen" TIMEFROM="0200" TIMETO="0400"
         DAYS="ALL" WEEKDAYS="1,2,3,4,5" DAYSCAL="WORKDAYS" CYCLIC="0">
      <INCOND NAME="ACCT900-ENDED-OK" ODATE="ODAT" AND_OR="A"/>
      <OUTCOND NAME="PAY010-ENDED-OK" ODATE="ODAT" SIGN="+"/>
      <OUTCOND NAME="ACCT900-ENDED-OK" ODATE="ODAT" SIGN="-"/>
      <ON STMT="*" CODE="NOTOK">
        <DOMAIL DEST="ops@example.test" SUBJECT="PAY010 failed"/>
      </ON>
    </JOB>
    <JOB JOBNAME="PAY020" MEMNAME="PAY020" MEMLIB="PROD.JCL" TASKTYPE="Job">
      <INCOND NAME="PAY010-ENDED-OK" ODATE="ODAT" AND_OR="A"/>
      <OUTCOND NAME="PAY020-ENDED-OK" ODATE="ODAT" SIGN="+"/>
    </JOB>
    <JOB JOBNAME="PAYCLEAN" MEMNAME="cleanup.sh" MEMLIB="/opt/pay/bin" NODEID="lnxpay01" TASKTYPE="Job">
      <INCOND NAME="PAY020-ENDED-OK" ODATE="ODAT" AND_OR="A"/>
    </JOB>
  </SMART_FOLDER>
</DEFTABLE>
"""


def _by_type(result, kind):
    return [entity for entity in result.entities if entity.type == kind]


def _edges(result, kind):
    return [edge for edge in result.edges if edge.type == kind]


def test_controlm_xml_jobs_with_schedule_conditions_and_jcl_member():
    assert sniff_format(CONTROLM_XML) == "controlm-xml"
    result = parse_scheduler_file(CONTROLM_XML, "sched/payroll.xml")
    [flow] = _by_type(result, "sched_flow")
    assert flow.name == "PAYROLL" and flow.meta["datacenter"] == "PRODDC"
    assert flow.meta["schedule"]["rule_calendars"] == ["WORKDAYS"]
    jobs = {job.name: job for job in _by_type(result, "sched_job")}
    pay010 = jobs["PAY010"]
    assert pay010.start_line == 6 and pay010.end_line == 15
    assert pay010.meta["schedule"] == {
        "from_time": "0200",
        "to_time": "0400",
        "days": "ALL",
        "weekdays": "1,2,3,4,5",
        "calendar": "WORKDAYS",
    }
    assert pay010.meta["member"] == "PAY010" and pay010.meta["library"] == "PROD.JCL"
    assert pay010.meta["waits_for"] == ["ACCT900-ENDED-OK"]
    assert pay010.meta["sets"] == ["PAY010-ENDED-OK"]
    assert pay010.meta["on_failure"][0]["action"] == "mail"
    assert jobs["PAYCLEAN"].meta["script"] == "/opt/pay/bin/cleanup.sh"

    after = {
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name): edge
        for edge in _edges(result, "SCHEDULED_AFTER")
    }
    # PAY020 wartet auf die Bedingung, die PAY010 setzt: innerhalb der Datei aufgelöst.
    pay020 = after[("PAY020", "PAY010")]
    assert pay020.resolution == "resolved" and pay020.meta["via"] == "condition"
    assert pay020.meta["condition"] == "PAY010-ENDED-OK" and pay020.src_start_line == 17
    waits = {edge.dst_name: edge for edge in _edges(result, "WAITS_FOR")}
    assert (
        waits["ACCT900-ENDED-OK"].resolution == "unresolved"
    )  # Erzeuger liegt in einem anderen Export
    submits = {edge.dst_name: edge.meta for edge in _edges(result, "SUBMITS")}
    assert submits["PAY010"]["target_kind"] == "jcl"
    assert submits["CLEANUP.SH"]["target_kind"] == "script"


CONTROLM_JSON = """{
  "PAYROLL": {
    "Type": "Folder",
    "ControlmServer": "PRODDC",
    "When": {"WeekDays": ["MON", "TUE"], "FromTime": "0200"},
    "Extract": {
      "Type": "Job:z/OS:Member",
      "MemberLibrary": "PROD.JCL",
      "MemberName": "PAY010",
      "eventsToAdd": {"Type": "AddEvents", "Events": [{"Event": "Extract-TO-Load"}]}
    },
    "Load": {
      "Type": "Job:Command",
      "Command": "load.sh",
      "eventsToWaitFor": {"Type": "WaitForEvents", "Events": [{"Event": "Extract-TO-Load"}]}
    },
    "Report": {"Type": "Job:Command", "Command": "report.sh"},
    "flow": {"Type": "Flow", "Sequence": ["Load", "Report"]}
  }
}
"""


def test_controlm_json_events_and_flow_sequence():
    assert sniff_format(CONTROLM_JSON) == "controlm-json"
    result = parse_scheduler_file(CONTROLM_JSON, "sched/payroll.json")
    [flow] = _by_type(result, "sched_flow")
    assert flow.meta["schedule"] == {"weekdays": ["MON", "TUE"], "from_time": "0200"}
    jobs = {job.name: job for job in _by_type(result, "sched_job")}
    assert jobs["Extract"].start_line == 6 and jobs["Extract"].end_line == 11
    assert jobs["Extract"].meta["member"] == "PAY010"
    after = {
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name): edge
        for edge in _edges(result, "SCHEDULED_AFTER")
    }
    assert after[("Load", "EXTRACT")].resolution == "resolved"
    assert after[("Report", "LOAD")].meta["via"] == "flow"


IWS_COMPOSER = """# Jobstreams Gehaltslauf
SCHEDULE MASTER#PAYROLL_DAILY
DESCRIPTION "Gehaltslauf"
ON RUNCYCLE WORK "FREQ=DAILY;INTERVAL=1"
EXCEPT FREEDAYS HOLIDAYS
AT 0200
FOLLOWS MASTER#ACCOUNTS_DAILY.@
:
MASTER#PAYEXTR
 AT 0230
MASTER#PAYLOAD AS LOAD
 FOLLOWS PAYEXTR
MASTER#PAYRPT
 FOLLOWS LOAD, MASTER#BILLING.BILLEND previous
END

MASTER#PAYEXTR
 SCRIPTNAME "/opt/pay/extract.sh -d today"
 STREAMLOGON payuser
 DESCRIPTION "Extrakt"
 RECOVERY STOP
"""


def test_iws_composer_streams_jobs_follows_and_definitions():
    assert sniff_format(IWS_COMPOSER) == "iws-composer"
    result = parse_scheduler_file(IWS_COMPOSER, "iws/payroll.txt")
    [flow] = _by_type(result, "sched_flow")
    assert flow.name == "PAYROLL_DAILY" and flow.meta["description"] == "Gehaltslauf"
    assert flow.meta["schedule"]["run_cycles"] == ['RUNCYCLE WORK "FREQ=DAILY;INTERVAL=1"']
    assert flow.meta["schedule"]["at"] == "0200"
    jobs = {
        (job.name, job.meta.get("definition", False)): job for job in _by_type(result, "sched_job")
    }
    assert jobs[("PAYEXTR", False)].meta["schedule"] == {"at": "0230"}
    assert jobs[("PAYLOAD", False)].meta["alias"] == "LOAD"
    definition = jobs[("PAYEXTR", True)]
    assert (
        definition.meta["script"] == "/opt/pay/extract.sh"
        and definition.meta["run_as"] == "payuser"
    )

    after = {
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name): edge
        for edge in _edges(result, "SCHEDULED_AFTER")
    }
    assert (
        after[("LOAD", "PAYEXTR")].resolution == "resolved"
        and after[("LOAD", "PAYEXTR")].src_start_line == 12
    )
    assert after[("PAYRPT", "LOAD")].resolution == "resolved"
    external = after[("PAYRPT", "BILLING.BILLEND")]
    assert external.resolution == "unresolved" and external.meta["modifier"] == "previous"
    stream = after[("PAYROLL_DAILY", "ACCOUNTS_DAILY")]
    assert (
        stream.meta["predecessor_flow"] == "ACCOUNTS_DAILY" and "predecessor_job" not in stream.meta
    )


ZOS_LOADER = """/* Application PAYROLL */
ADSTART ADID(PAYROLL) DESCR('GEHALTSLAUF') OWNER(PAYTEAM)
        CALENDAR(PRODCAL)
ADRUN   PERIOD(WORKDAYS) IAT(0200) TYPE(N) DESC('TAEGLICH')
ADOP    WSID(CPU1) OPNO(010) JOBN(PAY010) DESC('EINLESEN')
ADOP    WSID(CPU1) OPNO(020) JOBN(PAY020) DESC('BERECHNEN')
ADDEP   PREWSID(CPU1) PREOPNO(010)
ADDEP   PREADID(ACCOUNTS) PREWSID(CPU1) PREOPNO(090)
"""


def test_iws_zos_batch_loader_operations_and_dependencies():
    assert sniff_format(ZOS_LOADER) == "iws-zos-batchloader"
    result = parse_scheduler_file(ZOS_LOADER, "opc/PAYROLL")
    [flow] = _by_type(result, "sched_flow")
    assert flow.meta["calendar"] == "PRODCAL"
    assert flow.meta["schedule"]["run_cycles"][0] == {
        "period": "WORKDAYS",
        "input_arrival": "0200",
        "type": "N",
        "description": "TAEGLICH",
    }
    jobs = {job.name: job for job in _by_type(result, "sched_job")}
    assert jobs["PAY020"].meta["operation"] == "20" and jobs["PAY020"].meta["member"] == "PAY020"
    after = {
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name): edge
        for edge in _edges(result, "SCHEDULED_AFTER")
    }
    assert after[("PAY020", "PAYROLL.10")].resolution == "resolved"
    external = after[("PAY020", "ACCOUNTS.90")]
    assert (
        external.meta["predecessor_flow"] == "ACCOUNTS"
        and external.meta["predecessor_operation"] == "90"
    )
    assert {edge.dst_name for edge in _edges(result, "SUBMITS")} == {"PAY010", "PAY020"}


AUTOMIC = """<?xml version="1.0" encoding="ISO-8859-15"?>
<uc-export clientvers="12.3.0">
<JOBP AllowExternal="1" name="JOBP.PAYROLL">
<XHEADER state="1"><Title>Gehaltslauf</Title></XHEADER>
<JOBP state="2">
<JobpStruct mode="design">
<task Alias="" Col="1" Lnr="1" OType="&lt;START&gt;" Object="START"><predecessors/></task>
<task Alias="" Col="2" Lnr="2" OType="JOBS" Object="JOBS.PAY010">
<predecessors><pre Lnr="1" PreTaskState="ANY_OK"/></predecessors>
</task>
<task Alias="" Col="3" Lnr="3" OType="JOBS" Object="JOBS.PAY020">
<predecessors><pre Lnr="2" PreTaskState="ENDED_OK"/></predecessors>
</task>
<task Alias="" Col="4" Lnr="4" OType="&lt;END&gt;" Object="END">
<predecessors><pre Lnr="3" PreTaskState="ANY_OK"/></predecessors>
</task>
</JobpStruct>
</JOBP>
</JOBP>
<JOBS_UNIX name="JOBS.PAY020">
<ATTR_JOBS><HostDst>LNXPAY01</HostDst><Login>LOGIN.PAY</Login></ATTR_JOBS>
<SCRIPT><MSCRI><![CDATA[/opt/pay/calc.sh]]></MSCRI></SCRIPT>
</JOBS_UNIX>
<JSCH name="JSCH.NIGHTLY">
<JSCH><JSCHStruct>
<task Object="JOBP.PAYROLL" Lnr="1" StartTime="02:00" ><calendars><cale CaleName="CALE.WORKDAYS"/></calendars></task>
</JSCHStruct></JSCH>
</JSCH>
</uc-export>
"""


def test_automic_workflow_tasks_predecessors_jobs_and_schedule():
    assert sniff_format(AUTOMIC) == "automic-xml"
    result = parse_scheduler_file(AUTOMIC, "automic/export.xml")
    flows = {flow.name: flow for flow in _by_type(result, "sched_flow")}
    assert flows["JOBP.PAYROLL"].meta["description"] == "Gehaltslauf"
    jobs = {
        (job.name, job.meta.get("definition", False)): job for job in _by_type(result, "sched_job")
    }
    assert (("JOBS.PAY010", False) in jobs) and (("START", False) not in jobs)
    assert jobs[("JOBS.PAY020", True)].meta["host"] == "LNXPAY01"
    after = [
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name, edge.resolution)
        for edge in _edges(result, "SCHEDULED_AFTER")
    ]
    assert after == [("JOBS.PAY020", "JOBS.PAY010", "resolved")]
    [start] = _edges(result, "STARTS")
    assert start.dst_name == "JOBP.PAYROLL" and start.resolution == "resolved"
    assert start.meta["StartTime"] == "02:00" and start.meta["calendars"] == ["CALE.WORKDAYS"]


def test_language_detection_recognises_exports_by_content_only():
    assert detect_language("sched/payroll.xml", content=CONTROLM_XML) == "scheduler"
    assert detect_language("sched/payroll.json", content=CONTROLM_JSON) == "scheduler"
    assert detect_language("iws/payroll.txt", content=IWS_COMPOSER) == "scheduler"
    assert detect_language("opc/PAYROLL", content=ZOS_LOADER) == "scheduler"
    assert detect_language("pom/other.xml", content="<project><modelVersion/></project>") == "xml"
    assert detect_language("conf/app.json", content='{"Type": "Folder"}') == "configuration"
    assert detect_language("sched/payroll.xml") == "xml"


def test_unreadable_export_keeps_a_diagnostic_instead_of_failing():
    result = parse_scheduler_file("<DEFTABLE><FOLDER FOLDER_NAME='X'>", "broken.xml")
    assert result.diagnostics and result.diagnostics[0].code == "SCHEDULER_UNREADABLE"
    assert [entity.type for entity in result.entities] == ["sched_export"]


CA7 = """** CA-7 Jobliste
1LJOB,JOB=CLOSEFIL,LIST=ALL
JOB=CLOSEFIL LIST=ALL                                  DATE=06.198    PAGE 0001

   JOB    ----JCL----   SYSTEM  USR MAIN PROSE  SCHED  --NUMBER OF-   LAST-RUN
   NAME    ID  MEMBER   -NAME-  -ID -ID- DSNBR  DSNBR  STP DDS RUNS   DATE/TIME

 CLOSEFIL 255 CLOSEFIL CARDDEMO  000 ALL  *NONE* 000652 005 000 1058  06198/0700

        --------------------------- JOB INFORMATION ---------------------------
        . OWNER= *NONE*  JCLLIB=&CARDDEMOPRODJCL  ARFSET= *NONE*
        . DONT SCHEDULE BEFORE 03237 AT 0000

        --------------------------- TRIGGERED JOBS ----------------------------
           JOB=POSTTRAN SCHID=030      QTM=0100 LEADTM=0000 SUBMTM=

 1LJOB,JOB=POSTTRAN,LIST=ALL
 JOB=POSTTRAN LIST=ALL                                  DATE=06.198    PAGE 0001

   JOB    ----JCL----   SYSTEM  USR MAIN PROSE  SCHED  --NUMBER OF-   LAST-RUN
   NAME    ID  MEMBER   -NAME-  -ID -ID- DSNBR  DSNBR  STP DDS RUNS   DATE/TIME

 POSTTRAN 255 POSTTRN1 CARDDEMO  000 ALL  *NONE* 000652 005 000 1058  06198/0700

        --------------------------- REQUIREMENTS ----------------------------
           JOB=DALYEXTR
           DSN=PROD.DALY.TRANS
        --------------------------- TRIGGERED JOBS ----------------------------
           JOB=REPORT SCHID=030      QTM=0100 LEADTM=0000 SUBMTM=0000

1LJOB,JOB=CLOSEFIL,LIST=ALL

        --------------------------- TRIGGERED JOBS ----------------------------
           JOB=AUDIT SCHID=031      QTM=0100 LEADTM=0000 SUBMTM=0000
"""


def test_ca7_listing_jobs_members_triggers_and_requirements():
    assert sniff_format(CA7) == "ca7-ljob"
    assert detect_language("app/scheduler/CardDemo.ca7", content=CA7) == "scheduler"
    result = parse_scheduler_file(CA7, "app/scheduler/CardDemo.ca7")
    [flow] = _by_type(result, "sched_flow")
    assert flow.name == "CARDDEMO"
    jobs = {job.name: job for job in _by_type(result, "sched_job")}
    closefil = jobs["CLOSEFIL"]
    # Der zweite Block ergänzt nur: Zeilen bleiben die des ersten.
    assert (closefil.start_line, closefil.end_line) == (2, 15)
    assert closefil.meta["library"] == "&CARDDEMOPRODJCL"
    assert closefil.meta["schedule"] == {"not_before": "03237 0000"}
    posttran = jobs["POSTTRAN"]
    assert posttran.meta["member"] == "POSTTRN1" and posttran.meta["requires_datasets"] == [
        "PROD.DALY.TRANS"
    ]
    assert posttran.meta["schedule"]["schedule_ids"] == ["030"]
    assert jobs["AUDIT"].start_line == 34  # nur als ausgelöster Job gelistet
    after = {
        (edge.src_name.rsplit(":", 1)[-1], edge.dst_name): edge
        for edge in _edges(result, "SCHEDULED_AFTER")
    }
    assert after[("POSTTRAN", "CLOSEFIL")].meta["via"] == "trigger"
    assert after[("POSTTRAN", "CLOSEFIL")].resolution == "resolved"
    assert after[("REPORT", "POSTTRAN")].meta["schid"] == "030"
    assert after[("AUDIT", "CLOSEFIL")].src_start_line == 34
    requirement = after[("POSTTRAN", "DALYEXTR")]
    assert requirement.resolution == "unresolved" and requirement.meta["via"] == "requirement"
    assert {edge.dst_name for edge in _edges(result, "SUBMITS")} >= {"CLOSEFIL", "POSTTRN1"}
