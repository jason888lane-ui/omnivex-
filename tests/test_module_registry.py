from omnivex.module_registry import module_inventory


def test_inventory_exposes_all_seven_named_systems():
    inventory = module_inventory()
    assert {item["id"] for item in inventory["modules"]} == {
        "CORE", "QUANTUM", "PREDICT", "SENTINEL", "AUTONOMY", "NEXUS", "PROOF"
    }


def test_execution_is_fail_closed_and_never_enabled_by_registry():
    execution = module_inventory()["execution"]
    assert execution["status"] == "disabled"
    assert execution["order_submission_enabled"] is False


def test_registry_does_not_overstate_research_modules():
    modules = {item["id"]: item for item in module_inventory()["modules"]}
    assert modules["QUANTUM"]["status"] == "research_only"
    assert modules["PREDICT"]["status"] == "partial"
    assert modules["AUTONOMY"]["status"] == "partial"
    assert modules["SENTINEL"]["status"] == "implemented"
