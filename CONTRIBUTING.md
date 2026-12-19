# Bug reports and feature requests

This is a small solo project maintained by Topse. There are no code
contributions, no pull requests and no collaborators.

Please use the [issue tracker](https://github.com/Topse-/locaidash/issues)
for bugs and feature requests — that is the only way to reach the project.
The issue templates guide you through both.

Security vulnerabilities are **not** reported as public issues. Use GitHub's
private vulnerability reporting or the e-mail in [SECURITY.md](SECURITY.md).

## Before you open an issue

- Remove IP addresses, host names, device names, passwords and any other
  personal data from what you paste.
- One problem per issue; describe what you did, what happened and what you
  expected.

## License

The project is licensed under the GNU Affero General Public License v3.0 only
(AGPL-3.0-only). The maintainer may also offer the same code under other terms
(for example a commercial license) to people who ask.

## Development notes

- The app itself uses only the Python standard library (see README).
- The test suite is run with pytest (MIT license): `py -3 -m pytest -q`.
  pytest is not installed by the app and not needed at runtime.