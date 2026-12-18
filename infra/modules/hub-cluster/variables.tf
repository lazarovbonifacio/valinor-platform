variable "name" {
  description = "Name of the EKS Hub cluster."
  type        = string
  default     = "valinor-hub"

  validation {
    condition     = length(trimspace(var.name)) > 0
    error_message = "Cluster name must be a non-empty string."
  }
}

variable "kubernetes_version" {
  description = "Kubernetes <major>.<minor> version for the Hub EKS cluster."
  type        = string
  default     = "1.31"
}

variable "vpc_id" {
  description = "ID of the VPC where the Hub cluster security group and nodes will be provisioned."
  type        = string

  validation {
    condition     = length(trimspace(var.vpc_id)) > 0
    error_message = "vpc_id must be non-empty."
  }
}

variable "private_subnet_ids" {
  description = "List of private subnet IDs consumed from the network module."
  type        = list(string)

  validation {
    condition     = length(var.private_subnet_ids) >= 2
    error_message = "At least 2 private_subnet_ids across availability zones are required for EKS."
  }
}

variable "endpoint_public_access" {
  description = "Whether the Amazon EKS public API server endpoint is enabled (disabled by default)."
  type        = bool
  default     = false
}

variable "endpoint_public_access_cidrs" {
  description = "Restricted CIDR blocks allowed to reach the EKS public endpoint when enabled. Unrestricted 0.0.0.0/0 is forbidden."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.endpoint_public_access_cidrs, "0.0.0.0/0") && !contains(var.endpoint_public_access_cidrs, "::/0")
    error_message = "Unrestricted public CIDR blocks (0.0.0.0/0 or ::/0) are forbidden for the Hub cluster endpoint."
  }
}

variable "node_min_size" {
  description = "Minimum number of nodes in the Hub managed node group (1-3)."
  type        = number
  default     = 1

  validation {
    condition     = var.node_min_size >= 1 && var.node_min_size <= 3 && floor(var.node_min_size) == var.node_min_size
    error_message = "node_min_size must be an integer between 1 and 3."
  }
}

variable "node_max_size" {
  description = "Maximum number of nodes in the Hub managed node group (autoscaling cap 1-3, >= node_min_size)."
  type        = number
  default     = 3

  validation {
    condition     = var.node_max_size >= var.node_min_size && var.node_max_size <= 3 && floor(var.node_max_size) == var.node_max_size
    error_message = "node_max_size must be an integer between node_min_size and 3."
  }
}

variable "node_desired_size" {
  description = "Desired number of nodes in the Hub managed node group."
  type        = number
  default     = 1

  validation {
    condition     = var.node_desired_size >= var.node_min_size && var.node_desired_size <= var.node_max_size && floor(var.node_desired_size) == var.node_desired_size
    error_message = "node_desired_size must be an integer between node_min_size and node_max_size."
  }
}

variable "node_instance_types" {
  description = "EC2 instance types for the Hub managed node group."
  type        = list(string)
  default     = ["t3.medium"]
}

# FinOps Mandatory Tags inputs (permanent Hub environment: no TTLMinutes)
variable "owner_email" {
  description = "Valid email address of the requester / platform owner."
  type        = string
  default     = "sre@valinor.corp"

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+$", var.owner_email))
    error_message = "owner_email must be a valid email address containing '@'."
  }
}

variable "created_at" {
  description = "ISO-8601 UTC timestamp of creation."
  type        = string
  default     = ""
}
