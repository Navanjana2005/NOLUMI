# NOLUMI Note Builder skills

The `SKILL.md` files in this directory are original, project-specific
instructions. `markdown_note_builder.py` loads their instruction bodies into
the Note Builder's system prompt once when the backend module starts. The
current FreeAI chat-completions API does not provide a native skill-loading or
tool-invocation interface, so these instructions guide the model but do not
give it direct access to image search or other tools. The backend performs
image search after the model returns a validated image marker.

## Open-source research

Research informed these original instructions; their text and templates were
not copied:

- [LearnMD educational note skill](https://github.com/vende11s/LearnMD/blob/main/skills/learnmd/SKILL.md):
  concise teaching, source-grounded content, and purposeful visual aids.
- [Notes Generator skill](https://github.com/alijilani-dev/AI-Driven_Development/blob/main/sub_agents/study-notes/.claude/skills/notes-generator/SKILL.md):
  structured study notes and diagrams. Its exhaustive fixed template was not
  adopted because NOLUMI generates incremental transcript-chunk updates.
- [Learning Coach skill](https://github.com/sunnypatneedi/claude-starter-kit/blob/main/skills/personal/learning-coach/SKILL.md):
  active recall and complementary visual explanations. Rigid learning
  schedules and unsupported retention statistics were not adopted.
- [Teacher-to-Skills](https://github.com/JuneYaooo/teacher-to-skills/blob/main/SKILL.md):
  source provenance and explicit uncertainty.
- [Anthropic Skill Creator](https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md)
  and the [Agent Skills specification](https://agentskills.io/specification):
  focused skill scope and clear metadata conventions.

Pixabay integration follows the [Pixabay API documentation](https://pixabay.com/api/):
the backend caches search responses for 24 hours, attributes images, and
downloads chosen image files into lecture-managed local storage rather than
permanently hotlinking Pixabay media.
