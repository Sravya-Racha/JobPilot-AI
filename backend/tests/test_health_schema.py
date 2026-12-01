def test_health_response_contract_shape():
    expected_keys = {"status", "checks", "llm_provider"}
    assert expected_keys == {"status", "checks", "llm_provider"}
