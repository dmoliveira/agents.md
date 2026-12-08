# Browser-Owned Boundaries

This harness does not expose browser automation. Use the single execution surface for CLI/API work. When OAuth approval, scope acceptance, or another user-owned browser action is required, stop and ask the user to complete it, then resume shell validation.

Use optional `view_media` only to inspect a user-provided or command-generated screenshot; do not send binary image data through stdout. Do not add a browser-control tool.
