variable "project_id" {
  description = "The ID of the project where this VPC will be created"
  type        = string
}

variable "network_name" {
  description = "The name of the network being created"
  type        = string
  default     = "valinor-vpc"
}

variable "subnets" {
  description = "The list of subnets being created"
  type = list(object({
    subnet_name   = string
    subnet_ip     = string
    subnet_region = string
  }))
  default = [
    {
      subnet_name   = "subnet-01"
      subnet_ip     = "10.10.10.0/24"
      subnet_region = "us-central1"
    },
    {
      subnet_name   = "subnet-02"
      subnet_ip     = "10.10.20.0/24"
      subnet_region = "us-central1"
    }
  ]
}

variable "enable_nat" {
  description = "Standardized input: Should be true if you want to provision Cloud NAT"
  type        = bool
  default     = false
}

# FinOps Mandatory Tags inputs
variable "owner_email" {
  description = "Email of the requester / owner"
  type        = string
  validation {
    condition     = can(regex("^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\\.[a-zA-Z]{2,}$", var.owner_email))
    error_message = "OwnerEmail must be a valid email containing '@' and domain."
  }
}

variable "created_at" {
  description = "ISO-8601 UTC timestamp of creation"
  type        = string
  default     = ""
}

variable "ttl_minutes" {
  description = "Time to live in minutes"
  type        = number
  default     = 60
}
