output "cloud_run_service_url" {
  description = "HTTPS URL of the deployed Google Skills Coach Agent service."
  value       = google_cloud_run_v2_service.agent_service.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege service account attached to the agent."
  value       = google_service_account.agent_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository path for container images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent_images.repository_id}"
}
