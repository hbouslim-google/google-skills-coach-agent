variable "project_id" {
  description = "Target Google Cloud project ID for deploying the agent."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Artifact Registry, and Vertex AI."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run service name."
  type        = string
  default     = "google-skills-coach-agent"
}

variable "artifact_repo_id" {
  description = "Artifact Registry Docker repository ID."
  type        = string
  default     = "agent-containers"
}

variable "container_image" {
  description = "Full container image URI built from the root Dockerfile."
  type        = string
}

variable "api_key_secret_name" {
  description = "Secret Manager secret ID for optional Gemini API key."
  type        = string
  default     = "google-skills-coach-api-key"
}

variable "model_fast" {
  description = "Fast Gemini model for routing and parallel catalog lookup."
  type        = string
  default     = "gemini-2.5-flash"
}

variable "model_pro" {
  description = "Reasoning Gemini model for roadmap architecture and certification coaching."
  type        = string
  default     = "gemini-2.5-pro"
}

variable "max_instances" {
  description = "Maximum Cloud Run autoscaling instances."
  type        = number
  default     = 5
}
