include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//hub-cluster"
}

dependency "network" {
  config_path = "../network"

  mock_outputs = {
    vpc_id             = "vpc-0123456789abcdef0"
    private_subnet_ids = ["subnet-01111111111111111", "subnet-02222222222222222"]
  }
  mock_outputs_allowed_terraform_commands = ["validate", "plan"]
}

inputs = {
  name                     = "valinor-aws-hub"
  kubernetes_version       = "1.31"
  vpc_id                   = dependency.network.outputs.vpc_id
  private_subnet_ids       = dependency.network.outputs.private_subnet_ids
  endpoint_public_access   = false
  node_min_size            = 1
  node_max_size            = 3
  node_desired_size        = 1
  node_instance_types      = ["t3.medium"]
  owner_email              = "sre@valinor.corp"
}
