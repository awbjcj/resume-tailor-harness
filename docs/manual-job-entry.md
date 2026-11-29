# Manual job entry

If a job page won't import, open **Triage** or the discovery actions and choose
**Add job manually**. You or a browser assistant can fill in the form.

1. Read the posting and copy the **job title**, **company**, and **full job
   description**. These three fields are required by the form.
2. Copy any other details the posting gives you. That might include links, the
   job ID, dates, locations, work arrangements, office days, restrictions, job
   type, level, visa sponsorship, industry, company size, experience, tools,
   skills, or pay. Leave unknown fields blank. Separate locations with semicolons.
   Put each skill on its own line.
3. If you enter pay, use the currency from the posting, such as USD, and the
   same pay period, such as per hour or per year. The app saves the amount as entered.
4. Select **Save job**. When you see the saved ID, select **View saved job** to
   open it in Triage, or **Add another job** to start a new form. If you see an
   error, what you typed stays in the form so you can fix it or try again.

Every field has an associated visible label and a stable HTML `name`. All
optional sections are expanded, and selectors are native HTML selects. The form
supports English and Simplified Chinese and narrow screens.

Saving calls the existing authenticated `POST /api/jobs` route and does not
fetch the website or call an LLM. The job enters the normal workflow as `raw`
with source `manual`, using the existing active-job quota and deduplication
rules. From there, continue through discovery, approval, tailoring, and
application tracking. If you supply an application URL, it becomes the link used
to act on the job; the original posting URL stays in the manual metadata.

The API remains compatible with older `jdText`-only requests. Optional
`postedAt` and `details` are optional additions to its camelCase request.
Structured values are available immediately in `criteriaJson`. Their source is
recorded in `manual_details`, including references that are not used as board
filters. Later criteria extraction keeps explicitly entered values and can fill
unknown fields. Reprocessing and refreshes with richer descriptions also keep
manual facts when resetting derived criteria. Duplicate jobs that already have
progress keep their criteria and artifacts under the shared ingestion policy.
No database migration is required.

Validation covers the API/service path, extraction preservation, form submission
and error recovery, plus browser entry of every field in both languages at
375px and 1440px. Browser fixture tests mock the API; API tests use isolated
SQLite databases. These checks do not constitute hosted deployment validation.
