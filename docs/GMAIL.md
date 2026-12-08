# Gmail drafts (optional)

oppilot can put its application drafts into your Gmail Drafts folder, so you can review and send them from Gmail.

Three promises:

- oppilot **never sends** an email. It only creates drafts.
- It asks Google for **one permission only**: `https://www.googleapis.com/auth/gmail.compose`, which is the permission to create drafts.
- You create your **own** Google login key (OAuth client). Nobody else gets access to your account through it.

This is a one-time setup of about 15 minutes.

## 1. Install the Gmail extra

In the project folder, with your virtual environment active:

```
python -m pip install -e ".[gmail]"
```

## 2. Create a Google Cloud project

1. Go to https://console.cloud.google.com and sign in with your Google account.
2. Click the project name at the top, then **New project**. Name it `oppilot` (any name works) and create it.
3. Make sure that project is selected at the top.

## 3. Turn on the Gmail API

1. Open the menu, then **APIs & Services**, then **Library**.
2. Search for **Gmail API**, open it and click **Enable**.

## 4. Set up the consent screen

1. Open **APIs & Services**, then **OAuth consent screen**. (In newer consoles this is under **Google Auth Platform**.)
2. User type: **External**. Click **Create**.
3. App name: `oppilot`. User support email and developer contact: your own email address. Save and continue.
4. Scopes: click **Add or remove scopes** and add only `https://www.googleapis.com/auth/gmail.compose`. Save.
5. Test users: click **Add users** and add your own Gmail address. Save.

Leave the app in **Testing** mode. Only the test users you added can sign in, which is what you want for a personal tool. In Testing mode, Google may ask you to sign in again about once a week. That is normal.

## 5. Create the Desktop client key

1. Open **APIs & Services**, then **Credentials**, then **Create credentials**, then **OAuth client ID**.
2. Application type: **Desktop app**. Name: `oppilot`. Click **Create**.
3. Click **Download JSON**.
4. Save the file inside the project as `private/credentials.json`. Create the `private` folder if it does not exist. This is the default path in `config.yaml` (`gmail.credentials_file`).

## 6. Turn Gmail on in config.yaml

Open `config.yaml` and set:

```yaml
gmail:
  enabled: true
```

## 7. Sign in once

```
oppilot gmail-auth
```

A browser window opens. Sign in with the Gmail address you added as a test user, then allow the permission to **create and modify drafts**.

Google may show a screen that says the app has not been verified. This is expected for an app you made yourself. Click **Advanced**, then the link to continue to `oppilot`. Your sign-in is saved to `private/token.json`, and oppilot reuses it.

## 8. Create drafts

```
oppilot draft --gmail
```

Open Gmail and look in **Drafts**. Only offers that list an application email address get a Gmail draft. The others stay as files in `output/drafts`.

## Keeping it safe

- Keep `private/credentials.json` and `private/token.json` private. They are excluded from Git. Anyone with `token.json` can create drafts in your account.
- To revoke access, delete `private/token.json`, then remove the app at https://myaccount.google.com/permissions.
- If you publish the project, never upload the `private` folder.

## Troubleshooting

- **"Gmail support needs two extra packages"**: run `python -m pip install -e ".[gmail]"` in the active environment.
- **"Gmail is not authorized yet"**: run `oppilot gmail-auth` once.
- **"Access blocked" or "not a test user"**: add your Gmail address under **Test users** on the consent screen.
- **"Credentials file not found"**: check that the file is at `private/credentials.json`, or change `gmail.credentials_file` in `config.yaml`.
- **Google asks you to sign in again**: this happens regularly in Testing mode. Run `oppilot gmail-auth` again.
