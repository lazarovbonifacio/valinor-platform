mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
      arn        = "arn:aws:iam::123456789012:root"
      user_id    = "123456789012"
    }
  }

  mock_data "aws_partition" {
    defaults = {
      partition  = "aws"
      dns_suffix = "amazonaws.com"
    }
  }

  mock_data "aws_region" {
    defaults = {
      region = "us-east-1"
      name   = "us-east-1"
    }
  }

  mock_data "aws_iam_session_context" {
    defaults = {
      issuer_arn  = "arn:aws:iam::123456789012:root"
      issuer_id   = "123456789012"
      issuer_name = "root"
    }
  }

  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{\"Version\":\"2012-10-17\",\"Statement\":[]}"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/valinor-hub-mock-role"
    }
  }

  mock_resource "aws_iam_policy" {
    defaults = {
      arn = "arn:aws:iam::123456789012:policy/valinor-hub-mock-policy"
    }
  }

  mock_resource "aws_kms_key" {
    defaults = {
      arn    = "arn:aws:kms:us-east-1:123456789012:key/00000000-0000-0000-0000-000000000000"
      key_id = "00000000-0000-0000-0000-000000000000"
    }
  }

  mock_resource "aws_launch_template" {
    defaults = {
      id             = "lt-0123456789abcdef0"
      latest_version = 1
    }
  }

  mock_resource "aws_eks_cluster" {
    defaults = {
      arn      = "arn:aws:eks:us-east-1:123456789012:cluster/valinor-hub-test"
      endpoint = "https://valinor-hub-test.eks.local"
      certificate_authority = [{
        data = "LS0tLS1CRUdJTiBDRVJUSUZJQ0FURS0tLS0tCg=="
      }]
      identity = [{
        oidc = [{
          issuer = "https://oidc.eks.us-east-1.amazonaws.com/id/00000000000000000000000000000000"
        }]
      }]
    }
  }
}

mock_provider "time" {}

mock_provider "tls" {
  mock_data "tls_certificate" {
    defaults = {
      certificates = [{
        sha1_fingerprint = "0000000000000000000000000000000000000000"
      }]
    }
  }
}

variables {
  name               = "valinor-hub-test"
  vpc_id             = "vpc-0123456789abcdef0"
  private_subnet_ids = ["subnet-01111111111111111", "subnet-02222222222222222"]
  owner_email        = "sre@valinor.corp"
}

run "validate_hub_cluster_plan" {
  command = plan

  assert {
    condition     = output.cluster_name == "valinor-hub-test"
    error_message = "cluster_name output must match the configured cluster name"
  }

  assert {
    condition     = output.cluster_endpoint != null
    error_message = "cluster_endpoint output must be defined"
  }

  assert {
    condition     = output.kubeconfig_ref == "eks://us-east-1/valinor-hub-test"
    error_message = "kubeconfig_ref output must reference region and cluster name"
  }

  assert {
    condition     = contains(keys(output.eks_managed_node_groups), "hub_default")
    error_message = "hub_default managed node group must be planned"
  }

  assert {
    condition     = output.node_pool_scaling.min_size == 1
    error_message = "Hub node pool minimum size must default to 1"
  }

  assert {
    condition     = output.node_pool_scaling.max_size == 3
    error_message = "Hub node pool maximum size must default to 3"
  }

  assert {
    condition     = output.node_pool_scaling.desired_size == 1
    error_message = "Hub node pool desired size must default to 1"
  }

  assert {
    condition     = output.endpoint_access.public_access == false
    error_message = "Public API server endpoint must be disabled by default"
  }

  assert {
    condition     = output.endpoint_access.private_access == true
    error_message = "Private API server endpoint must be enabled"
  }

  assert {
    condition     = !contains(output.endpoint_access.public_access_cidrs, "0.0.0.0/0")
    error_message = "Unrestricted 0.0.0.0/0 public access CIDR must never be allowed"
  }

  assert {
    condition     = output.tags["OwnerEmail"] == "sre@valinor.corp"
    error_message = "OwnerEmail tag must be applied"
  }

  assert {
    condition     = output.tags["Environment"] == "hub" && output.tags["Environment"] != "ephemeral-demo"
    error_message = "Hub cluster Environment tag must be 'hub' and never 'ephemeral-demo'"
  }

  assert {
    condition     = !contains(keys(output.tags), "TTLMinutes")
    error_message = "Permanent Hub cluster must not carry a TTLMinutes tag"
  }
}

run "reject_unrestricted_public_cidrs" {
  command = plan

  variables {
    endpoint_public_access       = true
    endpoint_public_access_cidrs = ["0.0.0.0/0"]
  }

  expect_failures = [
    var.endpoint_public_access_cidrs,
  ]
}

run "reject_zero_min_nodes" {
  command = plan

  variables {
    node_min_size = 0
  }

  expect_failures = [
    var.node_min_size,
  ]
}

run "reject_min_nodes_above_three" {
  command = plan

  variables {
    node_min_size = 4
  }

  expect_failures = [
    var.node_min_size,
  ]
}

run "reject_max_nodes_above_three" {
  command = plan

  variables {
    node_max_size = 4
  }

  expect_failures = [
    var.node_max_size,
  ]
}

run "reject_max_nodes_below_min" {
  command = plan

  variables {
    node_min_size = 3
    node_max_size = 2
  }

  expect_failures = [
    var.node_max_size,
  ]
}
