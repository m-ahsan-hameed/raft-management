from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(1)
for style in doc.styles:
    if style.type in (WD_STYLE_TYPE.PARAGRAPH, WD_STYLE_TYPE.CHARACTER):
        style.font.name = 'Times New Roman'
        style.font.size = Pt(12)
        style.font.color.rgb = RGBColor.from_string('000000')
        fonts = style.element.get_or_add_rPr().rFonts
        for attr in ('asciiTheme','hAnsiTheme','eastAsiaTheme','cstheme'):
            fonts.attrib.pop(qn('w:'+attr), None)
        for attr in ('ascii','hAnsi','eastAsia','cs'):
            fonts.set(qn('w:'+attr), 'Times New Roman')
normal = doc.styles['Normal']
normal.paragraph_format.space_after = Pt(6)
normal.paragraph_format.line_spacing = 1.1
normal.paragraph_format.widow_control = True
for name, size in [('Title',19),('Heading 1',15),('Heading 2',13)]:
    st = doc.styles[name]
    st.font.size = Pt(size)
    st.font.bold = True
    st.font.italic = False
    st.paragraph_format.space_before = Pt(10)
    st.paragraph_format.space_after = Pt(6)
    st.paragraph_format.keep_with_next = True
    for border in st.element.xpath('./w:pPr/w:pBdr'):
        border.getparent().remove(border)
sec.different_first_page_header_footer = True
hp = sec.header.paragraphs[0]
hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
hp.add_run('RAFT-BASED KEY-VALUE STORE').font.size = Pt(9)
fp = sec.footer.paragraphs[0]
fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
field = OxmlElement('w:fldSimple')
field.set(qn('w:instr'), 'PAGE')
fp._p.append(field)
def p(t): doc.add_paragraph(t)
def h(t): doc.add_heading(t, 2)
def page(t):
    doc.add_page_break()
    doc.add_heading(t, 1)
def table(rows, widths):
    tb=doc.add_table(rows=0, cols=len(widths))
    tb.style='Table Grid'
    tb.autofit=False
    for col,w in zip(tb.columns,widths): col.width=Inches(w)
    for i,row in enumerate(rows):
        cells=tb.add_row().cells
        for c,w,v in zip(cells,widths,row):
            c.width=Inches(w)
            c.text=v
            for par in c.paragraphs:
                par.paragraph_format.space_after=Pt(3)
                for r in par.runs:
                    r.font.size=Pt(11)
                    r.bold=(i==0)
            if i==0:
                sh=OxmlElement('w:shd'); sh.set(qn('w:fill'),'E7E7E7'); c._tc.get_or_add_tcPr().append(sh)
        if i==0:
            tb.rows[0]._tr.get_or_add_trPr().append(OxmlElement('w:tblHeader'))

cover=doc.add_paragraph()
cover.paragraph_format.space_before=Pt(150)
cover.alignment=WD_ALIGN_PARAGRAPH.CENTER
cover.style='Title'
cover.add_run('Raft-Based Key-Value Store')
sub=doc.add_paragraph('Design, Implementation and Evaluation')
sub.alignment=WD_ALIGN_PARAGRAPH.CENTER
sub.runs[0].font.size=Pt(15)
sub=doc.add_paragraph('Project Technical Report')
sub.alignment=WD_ALIGN_PARAGRAPH.CENTER
sub.paragraph_format.space_before=Pt(24)

page('Abstract')
p('A replicated key-value store must keep its replicas consistent while individual processes fail or restart. This project implements a compact store in Node.js using the Raft consensus algorithm. Three nodes elect a leader, replicate commands in an ordered log, and apply committed commands to an in-memory map. The service exposes set, get and delete operations through an HTTP interface and provides a leader-aware client for discovery and retries.')
p('The implementation persists the current term, vote and log to a local JSON file. Atomic replacement of the state file supports recovery after process crashes. Writes are acknowledged after commitment and application, while reads use a ReadIndex-style barrier to confirm leadership and the required applied position. Request identifiers allow retried writes to return their earlier result without repeating the mutation.')
p('The project’s engineering report records 24 passing automated tests covering the state machine, integration, storage, persistence and crash recovery. A demonstration also exercises failover and full-cluster restart. These results support the behavior exercised by the tests. They do not establish performance under sustained load or behavior under every network and storage failure. The main limitations are fixed membership, full-log rewrites and the absence of log compaction.')
p('Keywords: Raft, distributed systems, consensus, key-value store, replication, recovery.')

page('Table of Contents')
toc=[('Abstract',2),('Introduction',4),('System Architecture',5),('Problem Statement',6),('Scope',7),('Objectives',8),('Methodology: Consensus Design',9),('Methodology: Implementation',10),('Methodology: Recovery and Testing',11),('Evaluation and Limitations',12),('Conclusion and References',13)]
for label,num in toc:
    par=doc.add_paragraph()
    par.paragraph_format.tab_stops.add_tab_stop(Inches(6.5), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    par.paragraph_format.space_after=Pt(12)
    par.add_run(label+'\t'+str(num))

page('Introduction')
p('A key-value store associates a key with a value and supports operations to retrieve or change that association. A single process can maintain the mapping directly. When several processes hold copies, however, they need a common way to order changes and decide which changes have taken effect. The project addresses this coordination problem with Raft, a leader-based consensus algorithm [1].')
h('Project context')
p('The store runs as a three-node cluster. Clients submit operations to the leader, which proposes changes in a replicated log. A majority is two nodes in this configuration. Once an entry is committed, each node can apply it in log order to its local state machine. This arrangement gives the replicas a shared sequence of mutations even when their progress differs temporarily.')
p('Raft separates leader election, log replication and commitment into related mechanisms. Terms identify successive election periods. Votes select a leader, and log consistency checks help replicas converge on the leader’s history. A node can restart with its durable term, vote and log, then recover its applied state as commitment becomes known [1, 2].')
h('Purpose of the report')
p('This report describes the problem, the project boundaries and the objectives of the implementation. It then explains how the design maps to the project files and how the documented tests evaluate the resulting behavior. The discussion focuses on a small educational implementation and its observable guarantees.')

page('System Architecture')
p('The architecture separates client access, consensus coordination, deterministic state application and durable storage. The HTTP server receives client requests and Raft messages. The consensus core manages the log and replication progress, while the key-value module applies committed commands to a map [2].')
table([('Component','Project files','Responsibility'),('Client','client.js','CLI, leader discovery and retries'),('HTTP interface','server.js, rpc.js','Route requests and exchange JSON messages'),('Consensus','raft.js, state.js','Elections, replication, commit and apply'),('State machine','kv.js','Validate and apply commands, retain retry results'),('Storage','storage.js','Save and load durable Raft state')],[1.35,1.65,3.5])
p('Table 1. Main components and responsibilities.')
p('A write travels from the client to the leader, enters the log and is sent to peers. The leader tracks replication and advances the commit index when the required conditions are met. Applying the committed entry produces the result returned to the client. Followers learn the leader’s commit position through replication messages and apply entries in order.')
p('A read follows a separate path. The leader confirms its authority with a majority and waits for the state machine to reach the relevant position. The client can use a leader hint from a follower to redirect subsequent requests. The status endpoint exposes local role and progress information for observation [2].')

page('Problem Statement')
p('The central problem is maintaining a coherent key-value state when requests, replication messages and process failures occur at different times. A successful response should correspond to a committed operation that remains available after an ordinary leader crash and election. A replica that has fallen behind must be able to recover the committed history before its state is treated as current.')
h('Ordering concurrent changes')
p('Two updates to the same key can produce different final values if replicas apply them in different orders. The system therefore needs a shared order for mutations. The log provides that order, and the commit index identifies the prefix that may be applied. An entry can exist on a node without being committed, so the service must track these states separately.')
h('Handling uncertain outcomes')
p('A client can lose its response after a write has been committed. Retrying with a new identity could apply the same operation again. The project addresses this ambiguity with a request identifier that remains stable across retries. The replicated state machine retains the result associated with that identifier [2].')
p('A further issue arises when a former leader remains reachable after losing contact with the majority. Its local data may be behind the cluster. The read path therefore confirms leadership with a majority before returning a value. When confirmation or commitment cannot be obtained, the service can return an unavailable response instead of claiming success.')

page('Scope')
p('The project covers a fixed cluster of three Node.js processes and a key-value interface over HTTP. Keys are non-empty strings and values can be JSON values. The implemented operations are set, get and delete. The client library and command-line interface support finding the leader and retrying eligible requests [2].')
h('Included capabilities')
p('The consensus layer handles randomized election timeouts, persisted votes and terms, log replication, majority commitment and ordered application. The service includes a leadership-confirming read path and request deduplication for writes. Each node saves its durable Raft state to a local file and can reload it after a process restart.')
p('The testing scope includes state-machine behavior, storage validation, integration across node processes, persistence and crash scenarios. A self-contained demo exercises normal operations and recovery using temporary cluster data. The project’s recorded results provide the evidence summarized in this report [2, 3].')
h('Boundaries')
p('The implementation has static membership and does not include range queries, transactions, watches or conditional updates. It stores the full log and does not implement snapshots or compaction. The test record covers process termination and restart, which leaves power-loss behavior and arbitrary network partitions outside the demonstrated results.')
p('The report evaluates functional behavior from the available project documentation. It does not claim measured throughput, latency targets or production readiness. Those questions would require additional experiments under defined workloads and failure conditions.')

page('Objectives')
p('The primary objective is to demonstrate a replicated key-value service whose nodes agree on the order of committed mutations and can recover their state after process crashes. The following objectives connect that goal to observable behavior.')
h('1. Establish leadership')
p('Implement elections using terms, votes and randomized timeouts. Persist the term and vote so that a restarted node retains its voting decision. Observe a leader emerge and a higher-term leader take over after the active leader stops.')
h('2. Replicate and apply commands')
p('Represent mutations as log entries and replicate them to peers. Commit entries using a majority and apply the committed prefix in order. Confirm that set and delete produce the expected state and that an uncommitted entry can be replaced during recovery.')
h('3. Provide consistent client operations')
p('Expose set, get and delete through the leader. Confirm leadership for reads, return a clear response when a node is not the leader, and reuse request identifiers when retrying writes. The client should be able to discover a replacement leader within its operation deadline.')
h('4. Recover and evaluate')
p('Persist the state needed for Raft recovery, reload it on restart and rebuild the key-value map from committed entries. Use automated tests and a demonstration to examine normal operation, failover, restart and loss of quorum. Record the limits of the evidence alongside the results.')

page('Methodology: Consensus Design')
p('The design follows the Raft roles of follower, candidate and leader. A follower starts an election after a randomized timeout without a valid leader message. The candidate increments its term, votes for itself and requests votes from peers. A majority elects the candidate. A node that observes a higher term updates its state and steps down [1, 2].')
h('Election and replication')
p('The project persists the term and vote before sending election messages or granting a vote. Vote requests include the candidate’s last log position and term so that voters can reject a less up-to-date candidate. On election, the leader appends a no-op entry in its current term and begins replication.')
p('The leader sends AppendEntries messages to peers. Each peer checks the preceding log position and term before accepting new entries. When logs disagree, the leader adjusts the next position for that peer and retries. The implementation serializes replication per peer so overlapping replies do not incorrectly move replication progress backward [3].')
h('Commitment and application')
p('The leader advances its commit index when a current-term entry is stored on a majority. Earlier entries in the prefix become committed with it. The state machine applies committed entries in index order. A write waiter receives its result after application. The current-term no-op helps a newly elected leader establish commitment for earlier entries.')
p('This design separates appending, committing and applying a command. The distinction matters during failure: a log entry that exists only on an isolated leader can remain uncommitted and may later be removed.')

page('Methodology: Implementation')
p('The implementation uses Node.js modules with no third-party runtime dependencies. The server routes JSON requests to the consensus core and the key-value interface. The state machine accepts validated commands and uses a map to hold values. A no-op changes no key. Set replaces the value for a key, and delete reports whether the key existed [2, 3].')
h('Read processing')
p('The leader first needs a committed entry from its current term. It records the commit index for the read, sends a heartbeat round and requires matching-term responses from a majority. It then waits until the local applied index reaches the recorded position before reading the map. If confirmation fails, the request returns an unavailable response.')
h('Client retries')
p('The client starts with a known leader when possible and otherwise tries configured nodes. A follower can return a leader hint. For each write, the client generates a request identifier and reuses it across attempts. The state machine stores the result associated with that identifier, allowing a repeated command to return the earlier result.')
p('The HTTP interface maps invalid requests to status 400, requests sent to a non-leader to 409, and unavailable operations to 503. The client uses bounded attempts and an overall deadline. These responses allow callers to distinguish invalid input from a temporary inability to complete an operation [2].')

page('Methodology: Recovery and Testing')
p('Each node stores its current term, vote and full log in a versioned JSON file. A save writes a temporary file, flushes it and renames it over the previous state file. Directory flushing is best effort where supported. The node validates stored state at startup and refuses to start from an invalid file [3].')
p('The commit index, applied index and key-value map are volatile. After restart, a node learns the committed position from the leader or through commitment of a current-term entry. Replaying the committed log rebuilds the map and request results. A restarted node can then catch up through normal replication.')
h('Test design')
p('The test suites use Node.js’s built-in test runner. Integration and crash tests start separate server processes on free ports with temporary data directories. Shorter timing settings reduce test duration. Tests poll observable conditions such as status and persisted state to determine when to proceed [3].')
p('The crash scenarios include an isolated leader with an uncommitted entry, repeated leader crashes and a lagging node that restarts before an up-to-date peer. The tests examine whether committed values remain readable, conflicting uncommitted entries are replaced and the lagging node catches up.')
p('The demo provides a complementary walkthrough of normal operations, failover, node rejoining and full-cluster restart. Process termination tests exercise recovery from abrupt exits. They do not reproduce a sudden loss of power or every possible disk failure.')

page('Evaluation and Limitations')
p('The engineering report records a Windows run on Node.js v24.13.0 in which all 24 automated tests passed [3]. The counts below describe that recorded run. They are not a new benchmark or an independent proof of correctness.')
table([('Suite','Tests','Main coverage'),('Key-value','5','Application, validation and deduplication'),('Integration','4','Client operations, failover and quorum loss'),('Storage','7','Round-trip, replacement and invalid files'),('Persistence','5','Durable votes, log recovery and restart'),('Crash','3','Conflicting entries and repeated recovery'),('Total','24','24 passed, 0 failed in recorded run')],[1.5,0.7,4.3])
p('Table 2. Documented automated test results.')
p('The recorded tests support the intended behavior for the scenarios exercised. In particular, they check that a leader without a quorum cannot acknowledge a write or serve a confirmed read, and that committed values survive the tested restart sequences.')
p('The full log is rewritten on persistent changes, so storage work can grow with the history. The request-result cache also grows with applied requests. Fixed membership limits operational flexibility, and a leader that loses quorum may retain its local role until it observes a higher term. Future evaluation could measure latency and throughput as log size increases and examine snapshot-based recovery.')

page('Conclusion and References')
p('The project demonstrates how a small replicated key-value service can combine Raft elections, an ordered log and deterministic application. The leader coordinates mutations, while majority commitment and durable state support recovery from the process failures covered by the project’s tests. Read confirmation and stable request identifiers address stale reads and uncertain write responses within the implemented design.')
p('The documented test run passed all 24 tests, and the demo illustrates failover and restart. The implementation remains a fixed-size educational system. Log compaction, bounded request-result retention and measurements under sustained workloads are useful directions for further work.')
h('References')
p('[1] Diego Ongaro and John Ousterhout. “In Search of an Understandable Consensus Algorithm.” Proceedings of the 2014 USENIX Annual Technical Conference, 2014.')
p('[2] Raft KV Store. README.md. Project documentation covering features, API, configuration, persistence and usage.')
p('[3] Raft KV Store. REPORT.md. Project engineering report covering design, recovery, test results, demonstration and limitations.')
doc.core_properties.title='Raft-Based Key-Value Store'
doc.core_properties.subject='Design, implementation and evaluation'
doc.save('Raft_KV_Store_Report.docx')
