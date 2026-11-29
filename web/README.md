# Web client

This is the part of Résumé Tailor Harness that runs in your browser. Use it to
find jobs, make resumes, and track your applications.

## Run it locally

Install the frontend dependencies, then start the development server:

```
npm install
npm run dev
```

Open the address Vite prints, usually <http://localhost:5173>. Requests to
`/api` are proxied to <http://127.0.0.1:8000> by default. Set
`VITE_API_PROXY_TARGET` when your local API uses another address.

## Useful commands

| Command | Purpose |
| --- | --- |
| `npm run dev` | Start the Vite development server. |
| `npm run lint` | Run the frontend lint checks. |
| `npm run test:run` | Run the Vitest suite once. |
| `npm run e2e` | Run the Playwright browser tests. |
| `npm run build` | Check translations, type-check, and build the production client. |

## English and Simplified Chinese copy

The app has English and Simplified Chinese text. When you change text in a
component, look for it in `src/i18n/auto-catalog.json`. If the text uses a
translation key, edit both languages in the source file under `src/i18n/`.
Write the Chinese wording for the same action or message.

After editing the catalog, regenerate the files the app loads. Then check for
missing translations and old entries.

```
npm run i18n:generate
npm run i18n:check
```

## Before you open a pull request

Run the checks that match your change. For most frontend work, that means:

```
npm run lint
npm run test:run
npm run build
```
