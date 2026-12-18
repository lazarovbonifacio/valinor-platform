include "root" {
  path = find_in_parent_folders("root.hcl")
}

terraform {
  source = "../../../modules//network-aws"
}

inputs = {
  name        = "valinor-aws-vpc"
  cidr_block  = "10.0.0.0/16"
  azs         = ["us-east-1a", "us-east-1b"]
  owner_email = "sre@valinor.corp"
}
