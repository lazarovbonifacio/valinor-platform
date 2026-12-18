variable "owner_email" {
  type        = string
  description = "Valid email address (must contain @) of the requester in Valinor Portal / Keycloak."

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+$", var.owner_email))
    error_message = "owner_email must be a valid email address containing '@'."
  }
}

variable "created_at" {
  type        = string
  default     = ""
  description = "ISO-8601 UTC provisioning timestamp. Defaults to timestamp() evaluated at apply time."

  validation {
    condition     = var.created_at == "" || can(regex("^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(\\.\\d+)?Z$", var.created_at))
    error_message = "created_at must be empty or an ISO-8601 UTC timestamp (e.g. 2026-09-06T10:00:00Z)."
  }
}

variable "ttl_minutes" {
  type        = number
  default     = 60
  description = "Maximum lifetime in minutes for the ephemeral demo environment (1 to 60)."

  validation {
    condition     = var.ttl_minutes >= 1 && var.ttl_minutes <= 60 && floor(var.ttl_minutes) == var.ttl_minutes
    error_message = "ttl_minutes must be an integer between 1 and 60."
  }
}

variable "environment" {
  type        = string
  default     = "ephemeral-demo"
  description = "Lifecycle environment marker. Only 'ephemeral-demo' emits TTLMinutes for FinOps Reaper tracking."

  validation {
    condition     = length(trimspace(var.environment)) > 0
    error_message = "environment must be a non-empty string."
  }
}
