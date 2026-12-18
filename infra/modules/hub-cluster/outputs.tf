output "cluster_name" {
  description = "The name of the EKS Hub cluster."
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "Endpoint for the EKS Hub Kubernetes API server."
  value       = module.eks.cluster_endpoint
}

output "kubeconfig_ref" {
  description = "Reference string to retrieve kubeconfig for the Hub cluster without embedding credentials in state."
  value       = format("eks://%s/%s", data.aws_region.current.region, module.eks.cluster_name)
}

output "node_pool_scaling" {
  description = "Effective autoscaling configuration of the Hub managed node pool."
  value = {
    min_size     = var.node_min_size
    max_size     = var.node_max_size
    desired_size = var.node_desired_size
  }
}

output "endpoint_access" {
  description = "Effective API server endpoint access policy."
  value = {
    public_access       = var.endpoint_public_access
    private_access      = true
    public_access_cidrs = var.endpoint_public_access ? var.endpoint_public_access_cidrs : []
  }
}

output "eks_managed_node_groups" {
  description = "Map of attribute maps for the EKS managed node groups created."
  value       = module.eks.eks_managed_node_groups
}

output "tags" {
  description = "Mandatory FinOps tags applied to the Hub cluster."
  value       = module.tags.tags
}
