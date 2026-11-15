# Skeleton only — not applied anywhere yet. Encodes the storage privacy rules from CLAUDE.md §10
# so they are reviewed as code from day one.

terraform {
  required_version = ">= 1.6"
  required_providers {
    google = { source = "hashicorp/google", version = "~> 6.0" }
  }
}

variable "project_id" { type = string }
variable "region" {
  type    = string
  default = "asia-south1" # Mumbai: keep Indian users' data in-region (DPDP Act)
}
variable "media_retention_days" {
  type        = number
  default     = 7
  description = "Hard backstop for user media + derived data. App-level jobs delete earlier (7 days after export)."
}

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_storage_bucket" "user_media" {
  name                        = "${var.project_id}-user-media"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false

  versioning { enabled = false } # deleted means deleted

  lifecycle_rule {
    condition { age = var.media_retention_days }
    action { type = "Delete" }
  }
}
