# Dedicated Account Registration

Use this skill when registering a new dedicated account for Muse on an external site, especially a site that needs an email and password form, shows a human-verification challenge, or issues an API key or access token afterwards. The full case record and reasoning live in the playbook note at `~/workspace/research_notes/dedicated-account-registration-playbook-20261031/note.md`. Read it when a step in this skill is ambiguous.

This playbook was proven end to end on Hugging Face on 2026-10-31, after an earlier attempt had stopped at "no Google login, password required".

## Fix the plan before opening the site

- Fix the account to use, the display name, and the username candidates in order before starting. Do not improvise them mid-flow.

- Fix the stop conditions before starting. Stop and report when a paid plan, a payment card, or phone or SMS verification becomes mandatory. Keep the work on the free tier, and leave out side effects the user did not ask for, such as creating repositories, uploading files, or publishing anything.

- Install and check the site's CLI or verification tool before registration when one exists. Having it ready makes the final connectivity proof immediate.

## Set the password through the Secure Vault

- Treat a password-only sign-up form as a step to arrange, not as a reason to stop the whole registration. Ask the user to set the password through a Secure Vault new-password card for the site's join page, and use the saved login from then on.

- Read the password rules from the form's own validation messages. When the saved password fails a rule, have the user set it again through the same card route instead of guessing a value.

- Watch for the login service filling a non-email value into the email field. Correct only that field back to the dedicated address, and leave the vault-filled password field untouched.

## Split the human verification with the user

- Prepare everything up to the human verification. Fill the form, choose the username, accept the required terms, and submit until the challenge appears.

- Stop the moment an image or audio challenge appears, leave the tab open on that challenge, and hand the browser to the user to solve it himself. Tell him exactly what is already filled and what the challenge asks, so he only has to solve.

- Do not spend many attempts solving a hard challenge yourself. Challenge answers and tokens expire, and time spent trying is what turned a solved puzzle into a 400 expired-input-response failure in the proven case.

- Ask the user to hand browser control back together with his done message. An update sent while he still controls the window does not reach the browser.

- After handback, re-observe the page before acting. The state may have changed, and the handback itself is not a confirmation of anything.

## Verify creation externally before retrying or logging in

- Never repeat a sign-up submission while creation is unconfirmed. Check an external signal first, such as the public profile page returning the account or a 404.

- When the account provably does not exist, retry the registration from the start under the same fixed plan. When it provably exists, drop the registration flow and continue from login instead.

- Complete email verification only when the site actually requires it, and use only that service's message in the dedicated inbox. Do not open unrelated mail.

## Hand the API token over through a Vault connection

- Leave the token creation dialog open. Its value is usually shown only there, and closing it makes the value unrecoverable.

- Open the page that displays the secret in Muse's own browser, signed in, and leave it there for the user's takeover copy. This applies to display pages that already exist, such as an authtoken page, not only to creation dialogs. Do not send the user off to open the dashboard in his own browser instead. That inconsistency was pointed out in the ngrok case on 2026-10-31, where the page itself had already been opened in the browser in an earlier run.

- Register the token as a Vault API connection instead of moving it through chat, a file, or a browser report. Take the authentication scheme, the API hosts, and the credential placement from the provider's official documentation before issuing the capture link.

- Expect the first pasted value to sometimes fail verification. When a value that was verifiably attached and approved is still rejected, create a fresh token with a distinguishable name, have the user enter that one through a reconnect link, and verify again. Do not resend the same value unchanged.

- Do not trust a copy button in the controlled browser. It failed silently in the proven case, and selecting the token text and copying it manually is what worked. Judge the copy by the verification result, never by the click.

- Verify in three parts without ever exposing the real value. Run a whoami-style API read through a surrogate helper and check it returns the expected account name, token name, and role. Run the CLI through a wrapper that passes the runtime surrogate as its token environment variable and check the logged-in user it prints. Run one light list read.

- Remember that some providers return the same error text for a missing credential and for a rejected one. Confirm the credential was attached and the request was approved before blaming the stored value.

## Record the outcome

- Call the registration complete only when the external existence check and the connectivity verification both pass. Record the account name, the profile URL, the verification state, the token name and role, and the commands that proved them. Never record a password, token value, or code.

- Mark a token or key that never verified as unusable and leave its deletion for when it is convenient. Do not mix that cleanup into the completion report.

## Related connectors

- Use `muse.connector_search` to find the connector for the site, and follow its doc when one exists. Build a custom connector for the token handover when the site has none, following the custom connector setup skill.
