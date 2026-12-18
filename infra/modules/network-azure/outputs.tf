output "vnet_id" {
  description = "The id of the newly created vNet"
  value       = module.vnet.vnet_id
}

output "vpc_id" {
  description = "Standardized VPC/VNet ID alias"
  value       = module.vnet.vnet_id
}

output "network_id" {
  description = "Standardized network ID alias"
  value       = module.vnet.vnet_id
}

output "public_subnet_ids" {
  description = "List of public subnet IDs"
  value       = [for name in ["public-subnet-1", "public-subnet-2"] : lookup(module.vnet.vnet_subnets_name_id, name, "")]
}

output "private_subnet_ids" {
  description = "List of private subnet IDs"
  value       = [for name in ["private-subnet-1", "private-subnet-2"] : lookup(module.vnet.vnet_subnets_name_id, name, "")]
}

output "tags" {
  description = "Corporate and FinOps tags"
  value       = module.tags.tags
}
