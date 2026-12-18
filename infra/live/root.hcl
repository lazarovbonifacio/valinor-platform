# infra/live/root.hcl
# Centralized Terragrunt root configuration for Plataforma Valinor Landing Zone.
# Configures remote state and provider generation per cloud adhering to global guardrails.

locals {
  # Parse cloud name from directory path (infra/live/<cloud>/...)
  path_relative_to_include = path_relative_to_include()
  path_components          = split("/", local.path_relative_to_include)
  cloud                    = length(local.path_components) > 0 ? local.path_components[0] : "gcp"

  # Standard environments and global identifiers
  environment = "ephemeral-demo"
  owner_email = "sre@valinor.corp"

  # Cloud-specific defaults
  aws_region   = "us-east-1"
  gcp_project  = "valinor-platform-prod"
  gcp_region   = "us-central1"
  azure_region = "eastus"
  oci_region   = "us-ashburn-1"

  # KMS / CMEK keys for encrypted remote state
  aws_kms_key_id     = get_env("VALINOR_AWS_STATE_KMS_KEY", "alias/valinor-state-key")

  # Provider contents map
  provider_contents = {
    aws   = format("provider \"aws\" {\n  region = \"%s\"\n}\n", local.aws_region)
    gcp   = format("provider \"google\" {\n  project = \"%s\"\n  region  = \"%s\"\n}\n", local.gcp_project, local.gcp_region)
    azure = "provider \"azurerm\" {\n  features {}\n}\n"
    oci   = format("provider \"oci\" {\n  region = \"%s\"\n}\n", local.oci_region)
  }
}

# --------------------------------------------------------------------------------------------------
# REMOTE STATE CONFIGURATION
# S3 Backend with Native S3 State Locking (use_lockfile = true) for all clouds
# --------------------------------------------------------------------------------------------------
remote_state {
  backend = "s3"

  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }

  config = {
    bucket       = "valinor-tofu-state-${local.cloud}"
    key          = "${path_relative_to_include()}/tofu.tfstate"
    region       = local.aws_region
    encrypt      = true
    kms_key_id   = local.aws_kms_key_id != "" ? local.aws_kms_key_id : null
    use_lockfile = true
  }
}

# --------------------------------------------------------------------------------------------------
# PROVIDER GENERATION
# --------------------------------------------------------------------------------------------------
generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = lookup(local.provider_contents, local.cloud, local.provider_contents["gcp"])
}
