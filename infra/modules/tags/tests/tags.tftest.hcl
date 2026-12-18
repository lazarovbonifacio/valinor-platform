run "valid_default_tags" {
  command = apply

  variables {
    owner_email = "demo@valinor.dev"
  }

  assert {
    condition     = length(keys(output.tags)) == 4
    error_message = "tags map must contain exactly 4 mandatory FinOps keys"
  }

  assert {
    condition     = output.tags["OwnerEmail"] == "demo@valinor.dev"
    error_message = "OwnerEmail must match owner_email input"
  }

  assert {
    condition     = output.tags["TTLMinutes"] == "60"
    error_message = "TTLMinutes must default to \"60\""
  }

  assert {
    condition     = output.tags["Environment"] == "ephemeral-demo"
    error_message = "Environment must always be \"ephemeral-demo\""
  }

  assert {
    condition     = can(regex("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$", output.tags["CreatedAt"]))
    error_message = "CreatedAt must be a non-empty ISO-8601 UTC timestamp"
  }
}

run "valid_explicit_created_at_and_ttl" {
  command = apply

  variables {
    owner_email = "alice@example.com"
    created_at  = "2026-09-06T10:00:00Z"
    ttl_minutes = 30
  }

  assert {
    condition     = output.tags["CreatedAt"] == "2026-09-06T10:00:00Z"
    error_message = "CreatedAt must preserve explicit created_at value"
  }

  assert {
    condition     = output.tags["TTLMinutes"] == "30"
    error_message = "TTLMinutes must stringify explicit ttl_minutes"
  }
}

run "reject_owner_email_without_at" {
  command = plan

  variables {
    owner_email = "invalid-email"
  }

  expect_failures = [
    var.owner_email,
  ]
}

run "reject_ttl_minutes_above_60" {
  command = plan

  variables {
    owner_email = "demo@valinor.dev"
    ttl_minutes = 61
  }

  expect_failures = [
    var.ttl_minutes,
  ]
}

run "reject_ttl_minutes_non_positive" {
  command = plan

  variables {
    owner_email = "demo@valinor.dev"
    ttl_minutes = 0
  }

  expect_failures = [
    var.ttl_minutes,
  ]
}

run "permanent_hub_omits_ttl" {
  command = apply

  variables {
    owner_email = "sre@valinor.corp"
    environment = "hub"
  }

  assert {
    condition     = output.tags["Environment"] == "hub"
    error_message = "Environment tag must preserve permanent hub marker"
  }

  assert {
    condition     = !contains(keys(output.tags), "TTLMinutes")
    error_message = "Permanent environments must not include TTLMinutes tag"
  }
}
