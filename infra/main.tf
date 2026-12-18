terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.92"
    }
  }

  required_version = ">= 1.2"
}

provider "aws" {
  region = "us-east-1"
}

# No backend block, on purpose: state stays local. Solo project, one
# workstation, and the stack is destroyed between sessions, so remote state
# and locking add nothing. terraform.tfstate can hold secrets in plaintext,
# so keeping it local and gitignored is the control. Cost accepted: if the
# state file is lost while resources are up, Terraform forgets them and they
# keep billing until deleted by hand; check the console after every destroy.
