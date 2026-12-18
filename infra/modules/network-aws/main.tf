terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

module "tags" {
  source = "../tags"

  owner_email = var.owner_email
  created_at  = var.created_at
  ttl_minutes = var.ttl_minutes
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.0"

  name = var.name
  cidr = var.cidr_block

  azs             = var.azs
  private_subnets = var.private_subnets
  public_subnets  = var.public_subnets

  enable_nat_gateway = var.enable_nat || var.enable_nat_gateway
  single_nat_gateway = var.single_nat_gateway

  tags = module.tags.tags
}
