# Safety

Opportunity Pilot helps you find and organise offers. It does not decide for you, and it never applies on your behalf. These rules protect you.

## Only official sources

- The tool only contacts the official websites that each source declares (for example a company's job board or a university's page).
- It uses https only. It skips anything that is not on the declared list.
- It respects robots.txt and waits between requests.
- It never logs in to a site, never fills in forms and never solves CAPTCHAs.

If an offer only appears on a random website, a social media post or a messaging group, check it on the official site before you act.

## Never pay to get an internship or a job

- A real employer, university or public programme does not charge you to apply or to be interviewed.
- Be very careful with anyone who asks for money for a "guaranteed" placement, visa, work permit, training kit or "processing fee".
- Some exchange programmes, such as AIESEC, may ask for a fee. Only pay after you have been formally accepted, and check the amount on the official page first. Never pay to be considered.
- Never send copies of your passport, bank details or card numbers to get an offer. Official forms are the only place to share identity documents, and only when you have decided to apply.

## Drafts are never sent automatically

- `oppilot draft` writes text files in `output/drafts`. It does not send them.
- With Gmail turned on, it only creates drafts in your Gmail Drafts folder. The Gmail permission used (`gmail.compose`) is the one needed to create drafts, and oppilot never calls the send function.
- Read every draft, change what needs changing, and send it yourself.
- Do not let a draft claim things that are not true. Check the skills, dates and the CV it mentions.

## Your data

- Your profile, CV, Gmail credentials and token stay on your computer. `config.yaml`, `private/` and `data/` are excluded from Git.
- A local AI model (Ollama) must run on your own computer. oppilot refuses to send your profile to any other address.
- If you run the search in GitHub Actions, the workflow uploads only the three report files, never drafts. Artifacts of a public repository can be downloaded by anyone, so keep the profile in the secret minimal, or keep the repository private.

## Scheduling

- `oppilot schedule install` creates a daily task for your user account only. `oppilot schedule remove` removes it.
- Use `oppilot schedule show` first if you want to see exactly what will be created.

## If something looks wrong

- If an offer asks you to move the conversation to a chat app, pay a fee, or hand over your bank or passport details before any interview, stop and report it to the official organisation.
- If you think you have shared sensitive details with a scammer, contact your bank and your national cybersecurity or consumer protection office.
