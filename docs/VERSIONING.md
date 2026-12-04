# Version numbers

Decided by Carlos on 4 Dec 2026. Format `vMAJOR.MINOR.FIX`. Before a release is proposed or published, the
number is chosen with this rule and said.

- **FIX** (third number): only corrects faults, texts or documentation. It adds no command or option, does not
  change what an existing command does, and adds or removes no package of the image.
- **MINOR** (second number; the third goes back to 0): adds something the user or the assistant can use (a command,
  an option, a function of the chat, a package in the image), or changes a visible behaviour, however small (a
  default value, a text the model reads as an instruction). What worked before works the same.
- **MAJOR** (first number): 1.0.0 comes out when Carlos decides to freeze the interface, that is, the `osyr`
  commands and their output, which is what the trained model learns. After that it goes up only when
  compatibility breaks: a command removed or renamed, the format of an output changed, or a change to the disk that
  `osyr update image` cannot apply. While in 0.x, a break raises MINOR and the changelog says so under the title
  "breaking".

Doubtful cases: a release that mixes fixes and new functions is MINOR. What only touches tests, the benchmark or
the publishing scripts does not change the image's version. In doubt between FIX and MINOR, it is MINOR.

By this rule v0.35.4 (Claude through Anthropic's API) should have been v0.36.0.
