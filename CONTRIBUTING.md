# Contributing

This is a small solo project. Bug reports and ideas are welcome as issues.

Pull requests: please open an issue first.

The project is licensed under the GNU Affero General Public License v3.0 only
(AGPL-3.0-only). The maintainer may also offer the same code under other terms
(for example a commercial license) to people who ask.

By submitting a pull request you confirm that:

- you wrote the contribution, or you have the right to submit it;
- you license the contribution to the public under AGPL-3.0-only; and
- you grant the maintainer a perpetual, worldwide, non-exclusive, royalty-free
  right to use, modify and sublicense the contribution, including under licenses
  other than the AGPL (for example a commercial license).

This is a simple contributor grant, not a formal CLA. If you cannot agree to it,
please do not open a pull request; issues and discussion are still welcome.

Do not submit code you did not write, or code from another project, without
clear license information.

Never include secrets, real IP addresses, host names or personal data.

## Development notes

- The app itself uses only the Python standard library (see README).
- The test suite is run with pytest (MIT license): `py -3 -m pytest -q`.
  pytest is not installed by the app and not needed at runtime.
