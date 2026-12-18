terraform {
  required_version = ">= 1.6.0"
}

locals {
  effective_created_at = var.created_at != "" ? var.created_at : timestamp()

  base_tags = {
    OwnerEmail  = var.owner_email
    CreatedAt   = local.effective_created_at
    Environment = var.environment
  }

  tags = tomap(
    var.environment == "ephemeral-demo"
    ? merge(local.base_tags, { TTLMinutes = tostring(var.ttl_minutes) })
    : local.base_tags
  )
}
