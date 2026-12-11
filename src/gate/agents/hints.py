from dataclasses import dataclass


@dataclass(frozen=True)
class Hint:
    problem: str
    fix: str
    example: str = ""
    verify: str = "Resubmit the tool: this finding should be gone."


SECRET = Hint(
    "A password, key or token is written inside the tool, so anyone who can read the tool can use it.",
    "Take the secret out of the tool and read it at run time from the platform's secret store or an environment variable. Treat the exposed key as leaked and have it replaced.",
    'api_key = os.environ["ERP_API_KEY"]  # not written in the file',
    "Resubmit: the secret scan should find nothing, and the AI review should no longer mention a credential.",
)
WRITE_CLASS = Hint(
    "The tool changes data in a company system but is classed as less sensitive than that data.",
    "Set `data_class` in tool.yaml to confidential or restricted, because a tool that changes a system of record needs the controls for those classes.",
    "data_class: confidential",
)
PERSONAL_DATA = Hint(
    "The tool handles personal data, but tool.yaml does not say so.",
    "Set `personal_data: true`, class the tool confidential or restricted, and fill in the `privacy` section: where the data is processed, the lawful basis and how long it is kept.",
    "personal_data: true\ndata_class: confidential\nprivacy:\n  data_location: uk\n  lawful_basis: legitimate_interests\n  retention_days: 90",
)
TRANSFER = Hint(
    "Personal data leaves the region (or goes to an AI model hosted outside it) without an accepted transfer mechanism.",
    "Keep the data, and any AI model that sees it, inside the region (the EU or UK). If it must leave, put the region's transfer tool in place with Legal (standard contractual clauses for the EU; the IDTA or UK Addendum for the UK) and record it in `privacy.transfer_mechanism`.",
)
LAWFUL_BASIS = Hint(
    "No lawful basis is recorded for using personal data.",
    "Agree with Legal or the data protection officer which lawful basis applies (for example contract or legitimate interests) and record it in `privacy.lawful_basis`.",
    "privacy:\n  lawful_basis: legitimate_interests",
)
DPIA = Hint(
    "Special-category data (such as health or union membership) is used without a data protection impact assessment.",
    "Complete an impact assessment with the data protection officer and record its reference in `privacy.dpia_ref`, or stop using that data.",
)
AUTOMATED = Hint(
    "The tool makes or sends decisions about people with no person checking them first.",
    "Add a step where a person reviews each decision before it takes effect, and tell the people affected. Only then set `privacy.human_review: true`: it must be true in the tool, not just in the file.",
)
RETENTION = Hint(
    "No retention period is declared for personal data.",
    "Decide how long the data is kept, record it in `privacy.retention_days`, and make the tool delete it after that.",
    "privacy:\n  retention_days: 90",
)

DESTINATION = Hint(
    "The code connects to a place (a web service or database) in a different region from the one the manifest declares, or the region could not be found.",
    "Either move the service or database into the declared region, or declare the real location in `privacy.data_location` and put an accepted transfer mechanism in `privacy.transfer_mechanism`. If the address is built at run time, put it in a connector so the gate can see it.",
    "privacy:\n  data_location: eu\n  transfer_mechanism: scc",
)

HINTS: dict[str, Hint] = {
    # security rules
    "secret": SECRET,
    "unapproved-write": Hint(
        "The tool can write to a company system on at least one path without anyone approving it first.",
        "Put an approval step before every write, on every branch. In an n8n flow that means a Wait-for-approval node before the write node on both sides of an IF.",
    ),
    "unapproved-connector": Hint(
        "The tool uses a connection to a company system that is not on the approved list.",
        "Use an approved connector for that system, or ask the platform team to review and approve the new one before you submit.",
    ),
    "egress-allowlist": Hint(
        "The tool sends data to a website that is not on the approved list.",
        "Remove the call, or use an approved connector instead. If the site is really needed, ask Security to review it; do not just declare it in tool.yaml.",
    ),
    "undeclared-egress": Hint(
        "The tool calls a website that tool.yaml does not mention.",
        "Remove the call. List a site under `egress` in tool.yaml only if it is approved.",
    ),
    "undeclared-write": Hint(
        "The tool writes to a system, but tool.yaml says it does not.",
        "Either remove the write, or declare it under `writes` and send it through the approved write process (the ERP journal posting, which has an approval step).",
    ),
    "risky-call": Hint(
        "The tool runs shell commands or treats text as code, which can run anything.",
        "Replace it with the library function that does the job. Never run text from a user or a file as code.",
    ),
    "unreviewed-step": Hint(
        "The workflow has a step the gate cannot read, so it cannot tell where that step sends data.",
        "Use an HTTP Request step to an approved connector if it can do the job. Otherwise tell the reviewer what the step sends and to whom.",
    ),
    "unknown-owner": Hint(
        "The owner named in tool.yaml is not in the company roster.",
        "Put a real owner's username in tool.yaml: someone who can answer questions about the tool.",
        "owner: priya.n",
    ),
    # what the AI review compares
    "ai-hardcoded-credential": SECRET,
    "ai-purpose-mismatch": Hint(
        "What the tool does does not match what its description says it does.",
        "Make the tool do what the description says, or make the description honest about what the tool does, then resubmit so the two agree.",
    ),
    "ai-undeclared-data-flow": Hint(
        "Data goes somewhere that tool.yaml does not declare.",
        "Remove that data flow. If it is needed, declare it in tool.yaml and get the destination approved first.",
    ),
    "ai-instruction-risk": Hint(
        "The tool's instructions contradict its purpose or tell it to do something risky.",
        "Remove or rewrite the instruction that causes it, and keep the instructions limited to the task in the description.",
    ),
    "ai-automated-decision": AUTOMATED,
    "ai-personal-data": PERSONAL_DATA,
    # country law
    "EU-01": TRANSFER, "UK-01": TRANSFER,
    "EU-02": LAWFUL_BASIS, "UK-02": LAWFUL_BASIS,
    "EU-03": DPIA, "UK-03": DPIA,
    "EU-04": AUTOMATED, "UK-04": AUTOMATED,
    "EU-06": DESTINATION, "UK-06": DESTINATION, "EU-05": RETENTION, "UK-05": RETENTION, "US-01": RETENTION,
    "NO-PACK": Hint("The tool lists a region that has no rules loaded yet.", "Remove that region from `regions`, or ask Legal to add rules for it."),
    # company and team policy
    "CO-01": Hint(
        "The company data policy says a tool that handles personal data must be classed confidential or restricted.",
        "Set `data_class` in tool.yaml to confidential or restricted.",
        "data_class: confidential",
    ),
    "CO-02": Hint(
        "The company data policy says company data may only be changed through an approved write process. A direct database write is not one.",
        "Stop writing to the database directly. Change company data only through the approved process (the ERP journal posting, which has a manager approval step), or ask Data Governance about a new approved process.",
    ),
    "FIN-01": WRITE_CLASS,
    "FIN-02": Hint(
        "The finance policy says finance data may only go to an AI model hosted in the UK or the EU.",
        "Use a model hosted in the UK or EU and record it in `llm.endpoint_region`, or do not send finance data to a model.",
        "llm:\n  used: true\n  endpoint_region: eu",
    ),
    "PC-01": Hint(
        "The project controls policy says its tools are read-only.",
        "Remove the write, or hand that step to the team that owns the write process.",
    ),
}

GENERIC = Hint("The gate found a problem with this tool.", "Read the finding and its source line, change the tool to remove the cause, and resubmit.")


def hint_for(rule: str) -> Hint:
    return HINTS.get(rule, GENERIC)
