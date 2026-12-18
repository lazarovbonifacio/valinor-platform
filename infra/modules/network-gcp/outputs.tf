output "network_id" {
  description = "The URI/ID of the VPC being created"
  value       = module.vpc.network_id
}

output "vpc_id" {
  description = "Standardized VPC ID alias"
  value       = module.vpc.network_id
}

output "network_name" {
  description = "The name of the VPC being created"
  value       = module.vpc.network_name
}

output "private_subnet_ids" {
  description = "List of IDs / names of private subnets"
  value       = [for k, v in module.vpc.subnets : v.id]
}

output "public_subnet_ids" {
  description = "List of IDs of public subnets (GCP subnets are private with cloud router/NAT)"
  value       = []
}

output "tags" {
  description = "Corporate and FinOps tags"
  value       = module.tags.tags
}
