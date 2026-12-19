# Deploy Rajai Mode on AWS Amplify Hosting

## Connect the GitHub branch

1. Push the prepared changes to `main` in `goodchanges/rajai-mode`. Check that the repository root on GitHub contains [amplify.yml](../amplify.yml) and that `web/package-lock.json` is up to date. Keep local environment files out of Git.
2. Open [AWS Amplify in Sydney](https://ap-southeast-2.console.aws.amazon.com/amplify/home?region=ap-southeast-2) and confirm **Asia Pacific (Sydney)**. Use the branch-based **Amplify Hosting** flow for [Next.js SSR](https://docs.aws.amazon.com/amplify/hosting/userguide/deploy-nextjs-app.html). From **All apps**, choose **Create new app** → **GitHub** → **Next**.
3. If prompted, sign in to GitHub and authorize the [AWS Amplify GitHub App](https://docs.aws.amazon.com/amplify/hosting/userguide/setting-up-GitHub-access.html). Choose **Only select repositories**, select `goodchanges/rajai-mode`, and choose **Install & Authorize**.
4. On **Add repository branch**, choose `goodchanges/rajai-mode` and branch `main`. Tick **My app is a monorepo** and enter `web` as the root directory. Choose **Next**. This path must match the [monorepo build specification](https://docs.aws.amazon.com/amplify/hosting/userguide/monorepo-configuration.html).
5. On **App settings**, use `rajai-mode` as the app name. Check that Amplify detects Next.js SSR and uses the repository's `amplify.yml`. The file takes precedence over the console build settings. With `appRoot: web`, commands run in `web/`. The build uses Node 22, runs `npm ci`, prepares `.env.production`, runs `npm run build`, and publishes `.next`. Leave static export and SPA rewrites off. Choose **Create and use a new service role** for SSR, or select an existing Amplify service role if you have one.
6. Expand **Advanced settings** and open **Environment variables**. Add or verify these three values for `main`. Enter each value without surrounding quotes.

   | Variable | Value |
   | --- | --- |
   | `BACKEND_URL` | `https://d8ng0e1f9ivws.cloudfront.net` (CloudFormation → `rajai-mode` → **Outputs** → `ApiUrl`, without a trailing slash) |
   | `API_KEY` | Copy the backend's existing `API_KEY` value privately from the ignored local `api/.env`. Use the same value as in `web/.env.local`. |
   | `AMPLIFY_MONOREPO_APP_ROOT` | `web` (usually filled in automatically) |

   Only the server-side proxy reads the two backend settings. Keep both names unprefixed. AWS warns that [people with access to deployment artifacts can read SSR environment values](https://docs.aws.amazon.com/amplify/hosting/userguide/ssr-environment-variables.html). Restrict that access. Keep the key out of chat, screenshots, Git, and logs. Redeploy after changing a value so the build refreshes `web/.env.production`.

7. Choose **Next**. On **Review**, confirm the repository, branch, and app root, then choose **Save and deploy**. Wait for the `main` branch to show a successful deployment. Copy its HTTPS origin, such as `https://main.<id>.amplifyapp.com`, without a path or trailing slash. Send only that URL to finish setup.

## Verify the deployment

- Rajai Mode shares one demo account. Anyone who can open the app can use its proxy to read meetings and control the notetaker. For a private demo, use [Hosting → Access control → Manage access](https://docs.aws.amazon.com/amplify/hosting/userguide/access-control.html), turn off **Manage access for all branches**, choose **Restricted-password required** for `main`, set a separate username and password, save, and redeploy the SSR branch. Keep the backend key private.
- Open the branch URL and check that the dashboard loads. In browser developer tools, the request to `/api/backend/meetings` should return HTTP 200. A 401 from the backend usually means the key is wrong. Fix it in [Amplify environment variables](https://docs.aws.amazon.com/amplify/hosting/userguide/setting-env-vars.html) and redeploy.
- After the URL is available, follow the [EC2 runbook](../deploy/ec2/RUNBOOK.md#amplify-origin-and-alert-links) to allow S3 uploads from both localhost and Amplify, set the server's `WEB_BASE_URL` for push links, and check CloudFront health. Leave EC2 running for the demo check.
- For a Teams test meeting you host, attach a small test selfie in **New meeting**. The upload runs when you submit the form. Verify that S3 accepts the POST. With notifications enabled on the deployed site's **Settings** page, tap a meeting alert and check that it opens the Amplify domain under `/alerts/`.

## Version compatibility

[AWS documents Next.js 12 through 15 for Amplify Hosting compute](https://docs.aws.amazon.com/amplify/hosting/userguide/ssr-amplify-support.html). This app pins Next.js and its ESLint config to 15.5.31 and React and React DOM to 19.3.1. Use Node 22 locally for the same build as Hosting.
