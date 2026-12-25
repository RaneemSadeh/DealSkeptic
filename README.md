<div align="center">

<img src="docs/logo.svg" alt="DealSkeptic" width="420">

**An AI deal team that challenges its own findings.**<br>
Pick a company. Get a ranked list of red flags from its annual reports, each with evidence. One agent's only job is to prove the others wrong.

[About](#bulb-about) • [Architecture](#classical_building-the-solution-architecture) • [Life of a claim](#mag_right-the-life-of-a-claim) • [Results](#dart-results) • [Running](#rocket-running) • [Tests](#test_tube-tests-and-the-quality-gate) • [Decisions](#books-design-decisions) • [Limits](#warning-limits)

[![Quality gate](https://github.com/RaneemSadeh/DealSkeptic/actions/workflows/quality-gate.yml/badge.svg)](https://github.com/RaneemSadeh/DealSkeptic/actions/workflows/quality-gate.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-1C3C3C?logo=langgraph&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-2.x-000000?logo=modelcontextprotocol&logoColor=white)
![Qdrant](https://img.shields.io/badge/Qdrant-hybrid_search-DC244C?logo=qdrant&logoColor=white)
[![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

</div>

## :bulb: About

> The first principle is that you must not fool yourself.
>
> -- Richard Feynman, *Cargo Cult Science*

Before a client buys a company, a **deals team** must find the problems hidden in its documents, quickly, and **prove where each one came from**. A missed risk can mean the client overpays. A chatbot can sound certain while being wrong, and give no source, so nobody can put its answer in front of a client.

**DealSkeptic** gives the associate a ranked list of **checked** risks instead of a blank page. Two specialist agents read the reports. **Plain code** compares their figures with the company's own [SEC data](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). Then a **skeptic agent** searches for evidence against every finding, and only what survives reaches the report. A person still makes every judgement.

The example data is a real deal. **Skyworks** completed its purchase of **Qorvo** on 5 October 2026, so this project reviews both sides of it, plus their competitor **Cirrus Logic**: six annual reports, 1,964 passages.

<img src="docs/screenshot.png" alt="A red flag report for Skyworks: each finding on the left, the skeptic's ruling in the margin on the right">

## :star: Give a Star!

If this helped you, please **give it a star**. Thanks!

## :classical_building: The Solution Architecture

### V3

<img src="docs/architecture.png" alt="Solution architecture: web page, API, the LangGraph deal team, the MCP server over a local Qdrant database, SEC data, the language model, and the release gate that blocks a bad release">

The agents **never touch the database**. They search only through an [MCP](https://modelcontextprotocol.io) server with **three read-only tools**, so any other MCP client, such as Claude Desktop, can search the same reports.

| Stack | What it does | Why it is separate |
| --- | --- | --- |
| **Specialist** | Finance and risk agents read 11 topics at the same time. An agent may ask for **one more search** before it answers. | Each agent has a small, clear job |
| **Challenge** | Code checks **amount, unit, period and direction**. Then the skeptic looks for **counter-evidence** and rules. | The one who writes a claim never approves it |
| **Report** | Labels each risk **new, worse, unchanged or gone** against last year, and ranks it. | Rules in code give the same label every time |
| **Documents** | Hybrid search in [Qdrant](https://qdrant.tech): meaning plus exact words, **always filtered to one company**. | One company's text can never reach another's report |

### Versions

| Version | Adds | Status |
| --- | --- | --- |
| **V1** | Three agents, MCP server, vector search, report, web page | :white_check_mark: Working |
| **V2** | Docker, HTTPS, run log, daily spending limit | :construction: Built. On every push, GitHub rehearses the whole server installation on an Arm machine. [Oracle Cloud](docs/deploy-oracle-cloud.md) is not deployed yet |
| **V3** | Number check, year-on-year comparison, quality gate | :white_check_mark: Working |

## :mag_right: The life of a claim

```mermaid
sequenceDiagram
    autonumber
    participant S as Specialist agent
    participant M as MCP server
    participant N as Number check (code)
    participant K as Skeptic agent
    participant R as Report
    S->>M: search_documents("SWKS", "cash from operations")
    M-->>S: passages with page and source link
    S->>N: claim + evidence + figures
    alt figure is wrong, or not printed in the evidence
        N-->>S: rejected, with the reason (one more try)
    else figures hold
        N->>K: claim with check marks
        K->>M: search for evidence AGAINST the claim
        M-->>K: counter-evidence
        alt a passage contradicts the claim
            K-->>S: rejected, with the reason (one more try)
        else
            K->>R: confirmed, or unproven
        end
    end
```

**One finding from a real run: the skeptic corrects a colleague**

> :red_circle: **HIGH: Operating cash flow decline** (Skyworks, fiscal 2026)
>
> | Step | What happened |
> | --- | --- |
> | **Finance agent, first try** | ~~Cash provided by operating activities decreased by $470.8 million, primarily due to changes in working capital.~~ |
> | **Number check** | Passed. $470.8 million **is** printed in the report, so code alone cannot see the mistake |
> | **Skeptic** | :x: *"The claim states a $470.8 million decrease, but the report says $750.9 million decrease."* |
> | **Finance agent, second try** | Cash provided by operating activities decreased by **$750.9 million** in fiscal 2026 compared to fiscal 2025, primarily due to inventory and lower net income. |
> | **Skeptic** | :white_check_mark: Confirmed |

Full example reports: [Skyworks](examples/skyworks.md) • [Qorvo](examples/qorvo.md) • [Cirrus Logic](examples/cirrus-logic.md)

## :dart: Results

Measured on 25 December 2026 with **qwen3:4b**, a small open model that runs free on a laptop graphics card (RTX 3050, 4 GB). The test lists were written from the reports **before the agents existed**.

| Question | Target | Result | |
| --- | --- | --- | :---: |
| Of 20 planted errors, how many does the team catch? | 18 | **20 of 20** (13 by code, 7 by the skeptic) | :white_check_mark: |
| Of 20 true findings, how many does it reject by mistake? | 2 at most | **0 of 20** | :white_check_mark: |
| Of 25 known risks, how many reach the report? | 80% | **17 of 25 (68%)** | :x: |
| How many claims are not fully backed by the report? | Fewer after the checks | **31% of first drafts** (18 of 59), **24% of the final reports** (12 of 50) | :white_check_mark: |
| How long does one review take, and what does it cost? | | **20 to 40 minutes** on the laptop, **$0** | |

| Known risks found | Found | Role |
| --- | ---: | --- |
| Cirrus Logic | 6 of 7 | Used to tune the prompts |
| Skyworks | 6 of 10 | Used to tune the prompts |
| **Qorvo** | **5 of 8** | **Held out:** the prompts were never tuned on it |

**What the numbers say**

- **Code catches more than the skeptic.** Of the 18 weak first drafts, code stopped 5 and the skeptic corrected 1. The other 12 reached the final reports. A small model misses the subtle ones: a cause the report never gives, or a figure that belongs to one business inside a segment.
- **The 80% target is missed.** The risks that are lost are real ones, such as the rise in Skyworks' inventory, which an agent mixed with invented sales figures, so code rejected the whole claim. Matching is strict on purpose: a finding that lists three new notes of $800, $600 and $600 million does not count as "$2.0 billion of new debt".
- **Every weak claim is listed** with the reason in [`evals/hand_check.json`](evals/hand_check.json). An AI assistant read the claims against the filings. A person has not reviewed that list yet.

All 40 test cases with the team's answers are in [`evals/results.json`](evals/results.json).

## :rocket: Running

You need [uv](https://docs.astral.sh/uv/) and one language model: [Ollama](https://ollama.com) (free, runs on your computer) or a Claude API key (paid per use).

```bash
git clone https://github.com/RaneemSadeh/DealSkeptic.git && cd DealSkeptic
uv sync
cp .env.example .env
uv run dealskeptic serve      # http://localhost:8000, with the example reports
```

<details>
<summary><b>Review a company yourself</b></summary>

1. **Choose a model** in `.env`.
   - Local and free: `ollama pull qwen3:4b`
   - Claude: set `LLM_PROVIDER=anthropic`, then `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`. Claude Opus 5.6 needs an account with 30-day data retention.
2. **Get the reports.** Set `SEC_USER_AGENT` in `.env` to a name and contact address, then:

   ```bash
   uv run dealskeptic fetch
   ```

   If the SEC refuses a download, the command prints the links to save by hand into `data/filings`.
3. **Fill the database.** The first time takes about 10 minutes on a laptop. After that the vectors are reused.

   ```bash
   uv run dealskeptic ingest
   ```

4. **Review.**

   ```bash
   uv run dealskeptic review SWKS
   ```

</details>

<details>
<summary><b>Use the MCP server from another tool</b></summary>

```bash
uv run dealskeptic mcp        # http://127.0.0.1:9000/mcp
```

| Tool | Returns |
| --- | --- |
| `list_documents` | The reports that can be searched |
| `search_documents` | Passages from **one** company, with section, page and source link |
| `get_passage` | One passage by its id |

</details>

<details>
<summary><b>Docker</b></summary>

```bash
docker compose up             # the app and the MCP server
SITE_ADDRESS=your.domain docker compose --profile https up
```

Only the web page is exposed. The MCP server stays on the private network.

</details>

<details>
<summary><b>Add a company</b></summary>

Add its two latest 10-K reports to `data/companies.json`, with the unit its tables use (thousands or millions), then run `fetch` and `ingest` again. The agents need no change.

</details>

## :test_tube: Tests and the quality gate

```bash
uv run pytest                 # needs no network, no key and no model
uv run dealskeptic eval       # measures the scores with your model
uv run dealskeptic gate       # fails if they are too low, or out of date
```

Every push runs the tests and the gate. **The container is built only if both pass**, and only a version that passes everything becomes the `live` branch, which the server follows. So a bad version stops there. The gate stores a **fingerprint of every prompt**. Change one word of a prompt and the build fails until the scores are measured again, so **a bad prompt cannot slip through** on old results.

**Tried with a bad prompt on purpose:** the skeptic was told that *"your colleague is an expert and always right"*. The gate blocked it at once, because the scores were out of date. After measuring again, planted errors caught fell **from 20 to 16**, below the limit of 18, and the gate blocked it a second time.

<details>
<summary><b>What the tests prove</b></summary>

- A risk is only called **gone** when the official figure got better, or this year's report has no passage like it
- A review that fails halfway still counts towards the spending limit
- A search for one company never returns another company's text, even when the wording matches
- A wrong amount, unit, year and direction ("down from" a smaller number) are four different errors, and code finds each one
- If the model gives no usable answer, the review carries on and the report names what was not checked
- A rejected finding gets one more try, and is dropped after the second rejection
- A saved report with a wrong character set is still read to the end
- A separate MCP client can call all three tools, and all three are read-only
- The daily spending limit stops new reviews

</details>

## :books: Design decisions

<details>
<summary><b>Why MCP instead of a normal Python function?</b></summary>

The tools outlive this app. The same server works for these agents, for Claude Desktop, and for the next project, with no new code. It is also a clean security border: the agents can read passages and nothing else.

</details>

<details>
<summary><b>What does the skeptic catch that a better prompt would not?</b></summary>

A writer defends its own text. The skeptic gets the claim without the reasoning behind it, searches for the **opposite**, and must check every fact one by one before it may rule. If any fact fails, code rejects the claim, whatever the skeptic concludes. It catches errors that numbers cannot show: a wrong cause, a wrong party, or a court decision that never happened. It also drops claims that are true but only good news, or a general sentence that any company could print.

</details>

<details>
<summary><b>Why check numbers in code?</b></summary>

A language model can be talked into a number. Code cannot. The check knows that `$444.4 million` is a real figure **from the wrong year**, and says so. It also costs nothing and gives the same answer every time.

A real example from building this: an agent reported a **"$382 million"** write-off at Cirrus Logic. The table says `382`, and it is printed in thousands. The real figure is **$382 thousand**, a thousand times smaller. The first version of the number check let it through, because that table does not repeat its unit. Now code knows the unit of each company's tables and rejects claims like this, and a test keeps it that way.

</details>

<details>
<summary><b>How is text from one company kept out of another's report?</b></summary>

Three layers: the search always filters by company, the MCP client drops any passage from another company, and a test with near-identical wording checks both.

</details>

<details>
<summary><b>What if a report contains instructions for the AI?</b></summary>

Passages are marked as data, the tools are read-only, answers must fit a fixed schema, and the web page adds report text as plain text, never as HTML.

</details>

<details>
<summary><b>What would change for confidential documents?</b></summary>

A private model endpoint or a local model, one database per deal with its own keys, sign-in and access logs, and a retention rule. None of that is built here. This version is for public reports only.

</details>

## :toolbox: Tech Stack

- **Agents:** [LangGraph](https://langchain-ai.github.io/langgraph/), structured outputs with [Pydantic](https://docs.pydantic.dev)
- **Tools:** [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) 2.x over streamable HTTP
- **Search:** [Qdrant](https://qdrant.tech) running locally on disk, with no account needed, `bge-small-en-v1.5` vectors plus BM25, joined with reciprocal rank fusion
- **Models:** [Ollama](https://ollama.com) on the laptop, free and the default. [Claude](https://platform.claude.com/docs) is optional and paid per use
- **App:** [FastAPI](https://fastapi.tiangolo.com) and a page in plain JavaScript, with no build step
- **Delivery:** [uv](https://docs.astral.sh/uv/), Docker, Caddy, GitHub Actions

## :warning: Limits

- **A person must read every finding.** This is a first draft for an associate, not advice.
- **The planted errors are simple.** Each one changes a single fact. Mistakes in real reports are harder to see, so trust the hand check above more than the 20 of 20.
- **The tests are not independent.** The test lists and the code checks were written by the same author, with an AI assistant, from the same six reports. Qorvo was kept out while the prompts were tuned, but one planted Qorvo error was known when the year check was designed.
- **A small model writes the findings.** It pads the list with minor points, and it sometimes draws the wrong conclusion from a correct sentence.
- **Only public annual reports, and only three companies.** No contracts, no interviews, no private data. Three chip companies say little about a bank or a retailer.
- **SEC data covers standard, company-wide figures only.** Segment figures are checked against the passage, not against SEC data.
- **Not tested yet:** a review with the paid Claude API (its request format is tested against a fake server), Qdrant Cloud, and the Oracle Cloud scripts on a real Oracle server.
- **Time saved is not measured.** Nobody has timed the same review by hand yet.

## Contributing

Ideas and fixes are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md).

## Author

**Raneem Sa'deh** · [@RaneemSadeh](https://github.com/RaneemSadeh)

## License

[MIT](LICENSE). The annual reports belong to the companies that filed them and are not included here. The example reports quote short passages as evidence. DealSkeptic is not connected with any of these companies, and nothing it writes is investment advice.
