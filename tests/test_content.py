from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fstar.agents import ROLES
from fstar.core.content import (ContentError, MAP_SCHEMA, REQUIRED_SLOTS,
                           build_artifact_map, extract_artifact,
                           load_mapping)
from fstar.core.evidence import EvidenceService
from fstar.core.store import TaskStore
from fstar.core.tasks import TaskService
from fstar.skills.registry import SKILLS, TEMPLATES, validate_resources
from fstar.core.evidence import EvidenceService
from fstar.core.store import TaskStore
from fstar.core.tasks import TaskService

ROOT = Path(__file__).resolve().parents[1]
# After the package restructure the bundled resources live in several source
# roots (resources/ for templates+references, src/fstar/skills/resources,
# src/fstar/agents/resources incl. runtime/). The tests exercise them as one
# bundle-shaped tree (the same shape the installer materializes), assembled
# here once per run.
def _assembled_bundle() -> Path:
    import shutil
    import tempfile

    bundle = Path(tempfile.mkdtemp(prefix="fstar-bundle-"))
    shutil.copytree(ROOT / "resources", bundle, dirs_exist_ok=True)
    shutil.copytree(ROOT / "src" / "fstar" / "skills" / "resources",
                    bundle / "skills", dirs_exist_ok=True)
    shutil.copytree(ROOT / "src" / "fstar" / "agents" / "resources",
                    bundle / "agents", dirs_exist_ok=True)
    shutil.copytree(ROOT / "src" / "fstar" / "agents" / "resources" / "runtime",
                    bundle / "runtime", dirs_exist_ok=True)
    return bundle


RESOURCES = _assembled_bundle()
atexit_register = __import__("atexit").register
atexit_register(lambda: __import__("shutil").rmtree(RESOURCES, ignore_errors=True))


def marker_mapping(kind="prd"):
    return {
        "schema": MAP_SCHEMA, "artifact_type": kind,
        "slots": {name: {"start_marker": "<%s>" % name, "end_marker": "</%s>" % name}
                  for name in REQUIRED_SLOTS},
        "items": {"mode": "markers", "start_template": "<item:{id}>",
                  "end_template": "</item:{id}>"},
        "references": {"mode": "markers", "prefix": "<ref:", "suffix": ">", "separator": "#"},
    }


def artifact_text(item_id="需求一", reference=None):
    slots = "".join("<%s>%s</%s>" % (name, "" if name == "reviewer" else name, name)
                    for name in REQUIRED_SLOTS)
    ref = "<ref:%s>" % reference if reference else ""
    return slots + "<item:%s>正文%s</item:%s>" % (item_id, ref, item_id)


class InventoryTests(unittest.TestCase):
    def test_exact_inventory_and_validator(self):
        self.assertEqual(10, len(SKILLS))
        self.assertEqual(6, len(ROLES))
        self.assertEqual(12, len(TEMPLATES))
        self.assertEqual([], list(validate_resources(RESOURCES)))
        self.assertEqual(4, len(list((RESOURCES / "templates").rglob("*.mapping.yaml"))))

    def test_current_inventory_rejects_missing_and_extra_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "resources"
            shutil.copytree(RESOURCES, root)
            (root / "agents" / "fstar-learn.md").unlink()
            (root / "agents" / "fstar-other.md").write_text(
                '---\nname: fstar-other\ndescription: "extra"\n---\n')
            diagnostics = validate_resources(root)
            self.assertTrue(any(d.code == "RESOURCE_MISSING" and d.path.endswith("fstar-learn.md")
                                for d in diagnostics))
            self.assertTrue(any(d.code == "RESOURCE_EXTRA" and d.path.endswith("fstar-other.md")
                                for d in diagnostics))

    def test_descriptions_and_frontmatter(self):
        descriptions = []
        for name in SKILLS:
            text = (RESOURCES / "skills" / ("fstar-" + name) / "SKILL.md").read_text()
            description = next(line for line in text.splitlines() if line.startswith("description:"))
            value = description.split(":", 1)[1].strip().strip('"')
            descriptions.append(value)
            self.assertLessEqual(len(value), 200)
            self.assertTrue(any("一" <= char <= "鿿" for char in value))
        self.assertLessEqual(sum(map(len, descriptions)), 2400)

    def test_fixed_package_ids_and_no_retired_inventory(self):
        routing = (RESOURCES / "runtime" / "routing.md").read_text()
        ids = {"planning-review", "persistent-task", "multi-agent", "project-governance"}
        self.assertTrue(all("`%s`" % item in routing for item in ids))
        for retired in ("fstar-finish", "fstar-recall", "fstar-ui", "test-cases.md", "review-log.md"):
            self.assertFalse((RESOURCES / "skills" / retired).exists())


class MappingTests(unittest.TestCase):
    def write_mapping(self, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "mapping.yaml"
        path.write_text(text)
        return path

    def test_load_mapping_rejects_duplicate_nonfinite_and_yaml(self):
        good = marker_mapping()
        loaded = load_mapping(self.write_mapping(json.dumps(good)))
        self.assertEqual(MAP_SCHEMA, loaded["schema"])
        for text, code in [('{"schema":"%s","schema":"x"}' % MAP_SCHEMA, "MAPPING_DUPLICATE_KEY"),
                           ('{"schema":"%s","artifact_type":"x","items":{"mode":"file"},"n":NaN}' % MAP_SCHEMA, "MAPPING_UNSUPPORTED_SYNTAX"),
                           ("schema: fstar.template-map.v1", "MAPPING_UNSUPPORTED_SYNTAX")]:
            with self.subTest(code=code), self.assertRaises(ContentError) as caught:
                load_mapping(self.write_mapping(text))
            self.assertEqual(code, caught.exception.code)

    def test_default_and_custom_title_language_id_extract(self):
        extraction = extract_artifact(artifact_text("功能-甲"), marker_mapping(), artifact="doc/prd.md")
        self.assertTrue(extraction.ok, extraction.diagnostics)
        self.assertEqual("功能-甲", extraction.items[0].id)
        self.assertEqual("", extraction.slots["reviewer"])

    def test_explicit_boundaries_support_arbitrary_layout(self):
        mapping = marker_mapping()
        mapping["items"] = {"mode": "explicit", "entries": [{"id": "任意 ID", "start_marker": "BEGIN", "end_marker": "END"}]}
        extraction = extract_artifact(artifact_text().split("<item:", 1)[0] + "BEGIN任意正文END", mapping, artifact="doc/prd.md")
        self.assertTrue(extraction.ok, extraction.diagnostics)
        self.assertEqual("任意 ID", extraction.items[0].id)

    def test_failure_cases_are_diagnostic(self):
        cases = []
        cases.append((artifact_text().replace("<author>", ""), marker_mapping(), "MARKER_COUNT"))
        cases.append((artifact_text("X") + "<item:X>again</item:X>", marker_mapping(), "MARKER_COUNT"))
        duplicate = marker_mapping(); duplicate["items"] = {"mode": "explicit", "entries": [{"id":"X","start_marker":"A","end_marker":"B"},{"id":"X","start_marker":"C","end_marker":"D"}]}
        cases.append((artifact_text().split("<item:", 1)[0] + "AtB CtD", duplicate, "DUPLICATE_ID"))
        for text, mapping, code in cases:
            with self.subTest(code=code):
                extraction = extract_artifact(text, mapping, artifact="doc/prd.md")
                self.assertIn(code, {item.code for item in extraction.diagnostics})

    def test_links_and_dependencies_shape(self):
        mapping = marker_mapping()
        extraction = extract_artifact(artifact_text("R-1", "doc/prd.md#R-1"), mapping, artifact="doc/prd.md")
        output = build_artifact_map([extraction])
        self.assertEqual(["R-1"], output["doc/prd.md"]["R-1"]["dependencies"])
        bad = extract_artifact(artifact_text("R-1", "doc/prd.md#missing"), mapping, artifact="doc/prd.md")
        with self.assertRaises(ContentError):
            build_artifact_map([bad])

    def test_cross_artifact_dependency_refused_until_core_contract_supports_it(self):
        extraction = extract_artifact(artifact_text("R-1", "doc/design.md#D-1"), marker_mapping(), artifact="doc/prd.md")
        design = extract_artifact(artifact_text("D-1"), marker_mapping("design"), artifact="doc/design.md")
        with self.assertRaisesRegex(ContentError, "artifact-local"):
            build_artifact_map([extraction, design])

    def test_mapping_separator_is_honored(self):
        mapping = marker_mapping()
        mapping["references"]["separator"] = "::"
        extraction = extract_artifact(artifact_text("R-1", "doc/prd.md::R-1"), mapping, artifact="doc/prd.md")
        self.assertTrue(extraction.ok, extraction.diagnostics)
        self.assertEqual(("doc/prd.md#R-1",), extraction.items[0].references)
        output = build_artifact_map([extraction])
        self.assertEqual(["R-1"], output["doc/prd.md"]["R-1"]["dependencies"])

    def test_invalid_reference_mapping_is_diagnosed(self):
        invalid_mode = {"schema": MAP_SCHEMA, "artifact_type": "prd",
                        "items": {"mode": "markers"}, "references": {"mode": "guessing"}}
        with self.assertRaises(ContentError) as caught:
            load_mapping(self.write_mapping(json.dumps(invalid_mode)))
        self.assertEqual("MAPPING_REFERENCES", caught.exception.code)
        mapping = marker_mapping()
        mapping["items"] = {"mode": "explicit", "entries": [{"id": "X", "start_marker": "A", "end_marker": "B"}]}
        mapping["references"] = {"mode": "explicit",
                                 "entries": [{"source": "ghost", "target": "doc/prd.md#X"}]}
        text = artifact_text().split("<item:", 1)[0] + "A body B"
        extraction = extract_artifact(text, mapping, artifact="doc/prd.md")
        self.assertIn("UNKNOWN_REFERENCE_SOURCE", {item.code for item in extraction.diagnostics})

    def test_invalid_extraction_cannot_build_map(self):
        invalid = extract_artifact("", marker_mapping(), artifact="doc/prd.md")
        with self.assertRaises(ContentError):
            build_artifact_map([invalid])


class CoreIntegrationTests(unittest.TestCase):
    def test_content_map_persists_and_core_hashes_marker_body(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            project = root / "project"; project.mkdir()
            (project / ".fstar").mkdir(); (project / ".fstar" / ".schema-version").write_text("1\n")
            store = TaskStore(project, user_home=root / "user", runtime_root=root / "runtime")
            task = TaskService(store).create(name="content", title="Content", description="R-1", actor={"role":"agent","id":"a"})
            relative = "doc/prd.md"; (project / "doc").mkdir()
            text = artifact_text("R-1")
            (project / relative).write_text(text)
            extraction = extract_artifact(text, marker_mapping(), artifact=relative)
            mapping = build_artifact_map([extraction])
            service = EvidenceService(store)
            service.persist_artifact_map("content", mapping=mapping, source={"ref":"fixture"})
            snapshot = service.snapshot("content", artifact=relative, items=["R-1"])
            self.assertEqual("R-1", snapshot["items"][0]["id"])
            persisted = store.read("content")["meta"]["templates"]["artifact_map"]
            self.assertEqual(mapping, persisted)
            self.assertNotIn("sha256", mapping[relative]["R-1"])


class ValidatorCoverageTests(unittest.TestCase):
    def copy_resources(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        target = Path(directory.name) / "resources"
        shutil.copytree(RESOURCES, target)
        return target

    def test_required_singletons_are_checked(self):
        root = self.copy_resources()
        (root / "runtime" / "routing.md").unlink()
        (root / "references" / "knowledge-format.md").unlink()
        diagnostics = list(validate_resources(root))
        missing = [item for item in diagnostics if item.code == "RESOURCE_MISSING"]
        self.assertTrue(any("routing.md" in item.path for item in missing))
        self.assertTrue(any("knowledge-format.md" in item.path for item in missing))

    def test_placeholder_declarations_are_enforced(self):
        root = self.copy_resources()
        plan = root / "templates" / "task" / "plan.md"
        plan.write_text(plan.read_text(encoding="utf-8") + "\n{{undeclared_name}}\n", encoding="utf-8")
        codes = {item.code for item in validate_resources(root)}
        self.assertIn("PLACEHOLDER_UNDECLARED", codes)

    def test_shipped_mapping_pairs_extract(self):
        self.assertEqual([], list(validate_resources(RESOURCES)))

    def test_broken_mapping_surfaces_as_diagnostic(self):
        root = self.copy_resources()
        (root / "templates" / "scenarios" / "software" / "prd.mapping.yaml").write_text(
            '{"schema": "fstar.template-map.v1", "schema": "duplicate"}', encoding="utf-8")
        codes = {item.code for item in validate_resources(root)}
        self.assertIn("MAPPING_DUPLICATE_KEY", codes)


class SemanticContentTests(unittest.TestCase):
    def all_text(self):
        return "\n".join(path.read_text() for path in RESOURCES.rglob("*.md"))

    def test_routing_negotiation_refusal_and_minimal_loop(self):
        text = (RESOURCES / "runtime" / "routing.md").read_text()
        for phrase in ("only one highest-value package", "After refusal", "do not ask again", "native implement", "independent `fstar-check`", "explicit user confirmation", "`fstar-debug` is core-automatic", "at most one automatic retry"):
            self.assertIn(phrase, text)
        # Init creates both roots; its initialization-only exemption is explicit.
        self.assertIn("Project initialization and its user-root creation are exempt", text)
        self.assertIn("later writes to specs, knowledge, rules, or memory still require", text)
        self.assertNotIn("tool-capability", text)
        # User-supplied planning material must be stored before implement dispatch.
        self.assertIn("A user-supplied planning document must be stored", text)
        self.assertIn("Never dispatch implement while user-supplied planning material is still unstored", text)
        self.assertIn("negotiate that grant first when absent", text)
        # Clarify hands off when nothing blocking is left open (C-16).
        self.assertIn("可边做边确认", text)
        self.assertIn("do not block the hand-off", text)

    def test_clarify_uses_frontier_rounds_and_fact_ownership(self):
        text = (RESOURCES / "skills/fstar-clarify/SKILL.md").read_text()
        for phrase in ("design tree", "frontier", "Ask the whole frontier in one round",
                       "Never ask the user for something you can look up yourself",
                       "nothing silently assumed",
                       "word the question so \"yes\" accepts the recommendation",
                       "recommended answer", "exact quote"):
            self.assertIn(phrase, text)
        # The empty-frontier hard gate is relaxed: non-blocking open questions
        # may carry a confirm-as-you-go marker (C-16); criteria and delivery
        # preference guidance happen at clarification close (C-09, C-13).
        self.assertIn("可边做边确认", text)
        self.assertIn("form the acceptance criteria (criteria.md)", text)
        self.assertIn("delivery preference", text)
        self.assertIn("preference clue", text)
        self.assertNotIn("Do not pass a non-empty frontier", text)
        template = (RESOURCES / "templates/task/clarify.md").read_text()
        for heading in ("## 背景与目标", "## 已核实事实与来源", "## 已确认结论", "## 假设与未知",
                        "## 候选方案与取舍", "## 开放问题", "## 被替代结论及原因", "## 下一步", "## 相关资料"):
            self.assertIn(heading, template)
        criteria = (RESOURCES / "templates/task/criteria.md").read_text()
        self.assertIn("A-001", criteria)

    def test_every_skill_declares_do_not_use_when(self):
        for skill_dir in sorted((RESOURCES / "skills").iterdir()):
            text = (skill_dir / "SKILL.md").read_text()
            self.assertIn("## Do NOT use when", text, skill_dir.name)

    def test_prompt_states_resource_covers_all_states(self):
        text = (RESOURCES / "runtime" / "prompt-states.md").read_text()
        for state in ("no_task", "planning", "in_progress", "awaiting_acceptance"):
            self.assertIn("[prompt-state:%s]" % state, text)
            self.assertIn("[/prompt-state:%s]" % state, text)
        for keyword in ("large", "small", "discussion", "read-only", "treat the work as large"):
            self.assertIn(keyword, text)
        # Natural-language user-facing wording, no command-style copy (D-007).
        for phrase in ("tell the user in one short line",
                       "Tell the user what was done and what the\nverification showed",
                       "tell the user in natural language what was done",
                       "do not phrase\nacceptance as a command for them to run"):
            self.assertIn(phrase, text)
        for state in ("no_task", "planning", "in_progress", "awaiting_acceptance"):
            block = text.split("[prompt-state:%s]" % state, 1)[1].split("[/prompt-state", 1)[0]
            self.assertNotIn("fstar ", block, state)
            self.assertNotIn("--", block, state)

    def test_learning_loop_rules_present(self):
        routing = (RESOURCES / "runtime" / "routing.md").read_text()
        for phrase in ("rejected ledger", "do not re-propose", "correction record",
                       "user's exact words as `user_signal`",
                       "accepted_via_rule", "priority or risk level alone never waives acceptance"):
            self.assertIn(phrase, routing)
        learn = (RESOURCES / "skills/fstar-learn/SKILL.md").read_text()
        self.assertIn("## Rejected-proposals ledger", learn)
        self.assertIn("## Procedure format", learn)
        self.assertIn("read procedures live", learn)
        self.assertIn("explicitly declined learning", learn)
        self.assertIn("Do not dispatch another agent or ask the user questions", learn)
        self.assertIn("do not interrupt the correction", learn)
        self.assertIn("require the grant covering the destination", learn)
        self.assertIn("exact proposal hash, scope and owners", learn)
        # Dispatch-first learning: the coordinator must actually dispatch the
        # background fstar-learn role instead of handling it inline.
        states = (RESOURCES / "runtime" / "prompt-states.md").read_text()
        reminder = " ".join(states.split("\n[skill-reminder]\n", 1)[1].split("[/skill-reminder]", 1)[0].split())
        self.assertIn("required first action", reminder)
        self.assertIn("native background Agent tool for the installed `fstar-learn` role", reminder)
        self.assertIn("before you compose your reply", reminder)
        self.assertIn("Do not substitute an inline proposal", reminder)
        self.assertIn("say so explicitly", reminder)
        self.assertIn("Report only an actual host acknowledgement", reminder)
        self.assertIn("not an ordinary task instruction or a transient detail", reminder)
        self.assertIn("explicit user refusal or instruction not to dispatch takes precedence", reminder)
        routing = (RESOURCES / "runtime" / "routing.md").read_text()
        self.assertIn("as its first action", routing)
        self.assertIn("call the host Agent tool before composing the reply", routing)
        self.assertIn("Never substitute an inline proposal", routing)
        self.assertIn("never claim a dispatch without one", routing)
        self.assertIn("not fire for ordinary task instructions or transient details", routing)
        self.assertIn("the dispatch is the required first action", learn)
        self.assertIn("an inline proposal never substitutes for it", learn)
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        self.assertIn("the required first action is a real background dispatch", execute)
        self.assertIn("an inline proposal never substitutes for it", execute)
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        self.assertIn("accepted_via_rule", execute)
        self.assertIn("correction record", execute)
        clarify = (RESOURCES / "skills/fstar-clarify/SKILL.md").read_text()
        self.assertIn("rejected-proposals ledger", clarify)
        self.assertIn("not asked again", clarify)
        capabilities = (RESOURCES / "runtime/capabilities.md").read_text()
        for phrase in ("Needed when the user states a durable convention",
                       "the user hands over a planning document",
                       "survive context\n  compaction or machine changes",
                       "independent write scopes"):
            self.assertIn(phrase, capabilities)

    def test_init_skill_explores_and_backfills_without_confirmation(self):
        text = (RESOURCES / "skills/fstar-init/SKILL.md").read_text()
        for phrase in ("Do not ask the user to confirm the discovered facts",
                       "Create the user root first when needed",
                       "fstar.knowledge.v1",
                       "never overwrite a user-authored spec",
                       "INDEX_BACKFILLED",
                       "empty or near-empty",
                       "Remove the temporary context file"):
            self.assertIn(phrase, text)
        for retired in ("tool_proposals", "tools.yaml", "Initial capability binding",
                        "tools_bridge", "tool-capability"):
            self.assertNotIn(retired, text)
        # Per-dimension detail skeletons (Trellis-style), exploration-driven.
        for phrase in ("per-dimension detail files",
                       "The detail set follows the topic's nature",
                       "no fixed global dimension list",
                       "Never overwrite a user-authored detail file",
                       "待补",
                       "database-guidelines.md` only when a data layer exists"):
            self.assertIn(phrase, text)
        self.assertIn("component-guidelines.md", text)
        self.assertIn("state-management.md", text)
        self.assertIn("type-safety.md", text)

    def test_natural_language_user_facing_wording(self):
        """D-007: user-facing copy is natural language; commands stay agent-internal."""
        routing = (RESOURCES / "runtime" / "routing.md").read_text()
        self.assertIn("## User-facing language", routing)
        self.assertIn("Never reply to the user with a fstar command line", routing)
        self.assertIn("records the actual conversation as the confirmation source", routing)
        self.assertIn("describe in natural language what was done", routing)
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        self.assertIn("tell the user in natural language what was done", execute)
        self.assertIn("never present a command line to the user as the way to confirm", execute)
        self.assertIn("the conversation quote and reference", execute)
        # The agent-internal commands remain documented (behavior unchanged).
        self.assertIn("`fstar accept <task> --awaiting`", execute)
        self.assertIn("`fstar accept <task> --unified`", execute)
        archive = (RESOURCES / "skills/fstar-archive/SKILL.md").read_text()
        self.assertIn("never as a command for the user to run", archive)
        self.assertIn("the user decides in conversation", archive)
        continuing = (RESOURCES / "skills/fstar-continue/SKILL.md").read_text()
        self.assertIn("explain the takeover, redispatch, or abandon options to the user in plain language", continuing)
        self.assertIn("never present the choices as commands for the user to run", continuing)
        init = (RESOURCES / "skills/fstar-init/SKILL.md").read_text()
        self.assertIn("explain the options in plain language", init)
        self.assertIn("never a command to hand to the user", init)

    def test_skill_boundaries_are_accurate(self):
        # fstar-continue boundary: rework during awaiting-acceptance is not a
        # replan; replan applies to in-progress, reopen to completed tasks.
        continuing = (RESOURCES / "skills/fstar-continue/SKILL.md").read_text()
        self.assertIn("a problem reported during awaiting-acceptance is handled by the rework transition", continuing)
        # fstar-plan boundary: the plan runs after user review of the settled
        # basis; it is not gated on the task already being in_progress (the
        # plan is formed while the task is still planning).
        plan = (RESOURCES / "skills/fstar-plan/SKILL.md").read_text()
        self.assertIn("the plan runs only after the user reviews the settled requirements", plan)
        self.assertNotIn("not in `in_progress` with user-reviewed", plan)
        # Simple session-only work can stay light; persistent development has a plan default.
        self.assertIn("simple and session-only", plan)
        self.assertIn("persistent development task", plan)

    def test_knowledge_spec_reading_stays_authorized(self):
        # Wording changes must not bypass authorization: discovery/reading
        # never implies write authorization; the learn pipeline is intact.
        routing = (RESOURCES / "runtime" / "routing.md").read_text()
        self.assertIn("Discovery and reading never imply authorization", routing)
        self.assertIn("never recorded silently", routing)
        learn = (RESOURCES / "skills/fstar-learn/SKILL.md").read_text()
        self.assertIn("save only when that exact content and scope are authorized", learn)
        self.assertIn("do not invent approval", learn)
        # Spec/knowledge reads for cross-project work resolve the target's
        # own specs; authorization boundaries are untouched.
        self.assertIn("later writes to specs, knowledge, rules, or memory still require", routing)


        archive = (RESOURCES / "skills/fstar-archive/SKILL.md").read_text()
        continuing = (RESOURCES / "skills/fstar-continue/SKILL.md").read_text()
        self.assertIn("only then", archive)
        self.assertIn("do not search history or issue archive reminders", continuing)

    def test_editor_background_conflict_and_ownership(self):
        plan = (RESOURCES / "skills/fstar-plan/SKILL.md").read_text()
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        editor = (RESOURCES / "agents/fstar-editor.md").read_text()
        # Multi-file document-edit coordination lives in fstar-execute since
        # the fstar-doc skill was retired.
        self.assertIn("background fstar-editor", execute)
        self.assertIn("Queue edits to the same file", execute)
        self.assertIn("stale-baseline", execute)
        self.assertIn("document-checklist.md", execute)
        self.assertIn("deliverables", execute)
        # User-supplied documents are ingested with user content as authority.
        self.assertIn("preserve their content as the authority", plan)
        self.assertIn("map it onto the applicable task template structure", plan)
        self.assertIn("Mark origin as user-supplied", plan)
        self.assertIn("never drafted-by-agent", plan)
        self.assertIn("meta.templates", plan)
        self.assertIn("Never add/delete IDs", editor)
        self.assertIn("protocol, not a security sandbox", editor)

    def test_check_self_repair_and_final_overall_check(self):
        text = (RESOURCES / "skills/fstar-check/SKILL.md").read_text()
        self.assertIn("repair production or test code", text)
        self.assertIn("finish with one overall check", text)
        self.assertIn("Do not recursively dispatch another checker", text)

    def test_knowledge_schema_and_language_keys(self):
        reference = (RESOURCES / "references/knowledge-format.md").read_text()
        self.assertIn("fstar.knowledge.v1", reference)
        self.assertIn("enforced rule > explicit project spec > default rule > confirmed memory", reference)
        self.assertIn("unreviewed memories are not loaded", reference)
        self.assertIn("never becomes a rule automatically", reference)
        self.assertIn("language.specs", reference)
        all_text = self.all_text()
        self.assertNotIn("language.task", all_text)

    def test_scenario_design_template_keeps_chapter_profile(self):
        design = (RESOURCES / "templates/scenarios/software/design.md").read_text()
        self.assertIn("674bea37cf2f6f25cd20dab93e1a54ae1f13ce66", design)
        for heading in ("## 7. 影响范围", "## 8. 配置与字典", "## 9. 附录、评审与版本"):
            self.assertIn(heading, design)
        self.assertNotIn("## 7. 测试与验收", design)

    def test_plan_structure_and_no_second_approval(self):
        plan = (RESOURCES / "templates/task/plan.md").read_text()
        for heading in ("## 整体思路：目标与交付", "## 步骤", "## 验证与交付",
                        "## 实际执行时如何维护", "## 有价值时再沉淀"):
            self.assertIn(heading, plan)
        self.assertIn("<!-- fstar:item:P-001:start -->", plan)
        for field in ("目的", "输入", "行动", "产出", "完成判据", "遇阻处理", "依赖与调整"):
            self.assertIn("- %s：" % field, plan)
        self.assertNotIn("Patterns to Mirror", plan)
        self.assertNotIn("Files to Change", plan)
        skill = (RESOURCES / "skills/fstar-plan/SKILL.md").read_text()
        self.assertIn("do not request a second plan approval", skill)
        # Execute must stop before implement dispatch on unstored user planning material.
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        self.assertIn("stop before dispatching implement", execute)
        self.assertIn("route it through fstar-plan storage first", execute)

    def test_criteria_template_declares_verdict_mode(self):
        criteria = (RESOURCES / "templates/task/criteria.md").read_text()
        self.assertIn("- 判定方式：machine / user-judgment", criteria)
        # A task with any user-judgment item may not use self-acceptance (S-4 K-4).
        self.assertIn("含任何 `user-judgment` 条目的任务不得走自验收规则", criteria)

    def test_criteria_mapping_extracts_items(self):
        mapping = load_mapping(RESOURCES / "templates/task/criteria.mapping.yaml")
        self.assertEqual("criteria", mapping["artifact_type"])
        self.assertEqual("markers", mapping["items"]["mode"])
        extraction = extract_artifact(
            (RESOURCES / "templates/task/criteria.md").read_text(encoding="utf-8"),
            mapping, artifact="criteria.md")
        self.assertTrue(extraction.ok, extraction.diagnostics)
        self.assertEqual(["A-001", "A-002"], [item.id for item in extraction.items])

    def test_execute_skill_self_acceptance_procedure(self):
        execute = (RESOURCES / "skills/fstar-execute/SKILL.md").read_text()
        for phrase in ("Self-acceptance closing procedure",
                       "active/enforced user rule",
                       "user-judgment`",
                       "Gate check",
                       "checks/self-acceptance.md",
                       "`fstar accept <task> --rule RULE.json --confirmation SOURCE.json`",
                       "`rule_ref`", "`quote`", "`criteria_refs`", "`report`", "`scope`",
                       "Never-covered list",
                       "Anti-drift",
                       "returns to awaiting-acceptance",
                       "priority or risk level alone never waives acceptance"):
            self.assertIn(phrase, execute, phrase)

    def test_check_role_card_final_check_is_read_only(self):
        text = (RESOURCES / "agents/fstar-check.md").read_text()
        self.assertIn("allowed_paths must be empty", text)
        self.assertIn("report problems back to the producer instead of modifying the delivery", text)
        self.assertIn("if you notice the delivery has been changed, state that fact", text)


if __name__ == "__main__":
    unittest.main()
