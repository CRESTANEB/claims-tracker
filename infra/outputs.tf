output "public_ip" {
  description = "Static Elastic IP of the instance."
  value       = aws_eip.app.public_ip
}

output "landing_page_url" {
  description = "Custom landing page served by Nginx."
  value       = "http://${aws_eip.app.public_ip}/"
}

output "app_url" {
  description = "The application, proxied by Nginx. Returns the custom 502 page until Task 6 has deployed it."
  value       = "http://${aws_eip.app.public_ip}/app/"
}

output "health_url" {
  description = "Application health check, proxied by Nginx."
  value       = "http://${aws_eip.app.public_ip}/health"
}

output "ssh_command" {
  description = "How to connect. Only works from the address in ssh_allowed_cidr."
  value       = "ssh -i ${replace(var.ssh_public_key_path, ".pub", "")} ubuntu@${aws_eip.app.public_ip}"
}

output "instance_id" {
  description = "EC2 instance ID, used by SSM Run Command in Task 6."
  value       = aws_instance.app.id
}

output "bucket_name" {
  description = "Private S3 bucket for build artifacts and database backups."
  value       = aws_s3_bucket.artifacts.id
}

output "bucket_arn" {
  description = "Bucket ARN, used by the IAM policy in Task 6."
  value       = aws_s3_bucket.artifacts.arn
}

output "ami_id" {
  description = "Which Ubuntu image was actually chosen."
  value       = data.aws_ami.ubuntu.id
}

output "github_actions_role_arn" {
  description = "Role GitHub Actions assumes through OIDC. Set as the AWS_ROLE_ARN repository variable."
  value       = aws_iam_role.github_actions.arn
}

output "alerts_topic_arn" {
  description = "SNS topic the CloudWatch alarms publish to."
  value       = aws_sns_topic.alerts.arn
}

output "alert_email_status" {
  description = "Whether an email subscription exists. It must be confirmed from the AWS email before anything is delivered."
  value       = var.alert_email == "" ? "no subscription - set alert_email in terraform.tfvars" : "subscribed: ${var.alert_email} (confirm the link AWS emails you)"
}
