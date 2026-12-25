# Reports

A report turns a pentest into something a person can hand over. It has a title, a template and an executive summary that someone writes, and numbered **versions** that freeze what the pentest held when each was generated.

## Writing one

On a pentest, **Reports** → **Write a report**, then give it a title, choose a template and write the summary (up to 20,000 characters). **Generate a new version** takes the snapshot. A version never changes afterwards: change the findings or the summary and generate another. A report keeps up to 500 versions, and a pentest up to 200 reports.

A version holds:

- the pentest's name, client and box;
- the scope (in, out, excluded paths, methods) and the rules of engagement;
- the methodology and how every test of the checklist ended;
- the findings, with their ratings, CVEs, remediation and evidence;
- a short account of every result.

Sealed evidence stays sealed, discovered passwords and tool output are not included, and the whole snapshot is passed through the same redaction the logs use before it is stored. Redaction recognises common shapes of secrets, not every one, so read a report before you send it.

## Templates and formats

| Template      | What the HTML and PDF files hold                                  |
| ------------- | ----------------------------------------------------------------- |
| **Standard**  | The summary, the findings, the scope, the method and the appendix |
| **Executive** | The summary and the findings                                      |

A version can be previewed in the app and downloaded as **JSON**, **Markdown**, **HTML** or **PDF**. JSON and Markdown always hold everything; HTML and PDF follow the template. The PDF uses a standard font, so a character it does not have is written as `?`.

## Who can do what

Everyone signed in can read, preview and download. An administrator writes, changes, generates and deletes. A pentest that is archived or in the trash keeps its reports readable and takes no new report or version. Creating, changing, generating, deleting and every download are in the audit log.

## API

| Request                                                  | Who   | What it does                        |
| -------------------------------------------------------- | ----- | ----------------------------------- |
| `GET /api/pentests/{id}/reports`                         | any   | The reports of a pentest            |
| `POST /api/pentests/{id}/reports`                        | admin | Write a report                      |
| `GET /api/reports/{id}`                                  | any   | One report and its versions         |
| `PATCH`, `DELETE /api/reports/{id}`                      | admin | Change or delete it                 |
| `POST /api/reports/{id}/versions`                        | admin | Generate the next version           |
| `GET /api/reports/{id}/versions/{number}`                | any   | The content of a version            |
| `GET /api/reports/{id}/versions/{number}/export?format=` | any   | `json`, `markdown`, `html` or `pdf` |
