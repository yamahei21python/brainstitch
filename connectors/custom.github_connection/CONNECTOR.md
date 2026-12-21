# GitHub connection links and disconnect

- Use this amendment only for GitHub connection, reconnection, and disconnect steps.

## Issue one link

- Issue a single link and tell the user to use only that link from start to finish.

- Do not issue a replacement link while an earlier link is still in progress without first telling the user to discard the earlier link.

- Treat a replacement link as superseding every earlier link for the same step.

- Ask the user to confirm they are opening the latest link before you diagnose a link error.

## Disconnect on both sides

- Explain before disconnecting that Muse and GitHub keep separate records of the connection.

- Verify that Muse reports the connector as not connected after you disconnect the Muse side.

- Tell the user that the Muse side disconnect alone does not remove an installed GitHub App or an authorized OAuth App on the GitHub side.

- Direct the user to remove an installed app at Settings > Applications > Installed GitHub Apps > Muse > Uninstall.

- Direct the user to revoke an authorization only at Settings > Applications > Authorized OAuth Apps > Muse > Revoke.

- Ask which GitHub screen still shows Muse when the user says nothing has changed after a Muse side disconnect.

## Recover from errors

- Stop issuing new links when the user reports a wrong link or a link completion error.

- Check the current connection status before diagnosing a link error.

- When the user says they finished but the status still shows not connected with no accounts, state the mismatch plainly once and ask for only one diagnostic, a screenshot of the final screen or its exact wording, instead of a list of questions about each step.

- If the user repeats that they finished without new screen information, do not repeat the same status check or the same questions. Offer one next step instead, either pausing the attempt for later or clearing the Muse side and starting over with a single new link after telling the user to discard the earlier link.

- Use only the latest issued link for the next attempt and tell the user to ignore every earlier link.

## Related skills

- Use `muse.skill_search` to find other skills and `muse.connector_search` to find other connectors.
