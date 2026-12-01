# Security policy

Please **don't** open a public issue for security problems.
Report them privately: [Security → Report a vulnerability](https://github.com/7oolguy/WallUp/security/advisories/new).

Relevant areas include the model loader (`wallup/models.py` uses a restricted unpickler and pinned SHA-256 hashes),
image decoding of untrusted files and URLs (`wallup/sources.py`), and the wallpaper/OS integration.

Only the latest release is supported. You should get a first reply within a week.
