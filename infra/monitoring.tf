# Monitoring that does not live on the instance.
#
# Prometheus, Grafana and Alertmanager run on the instance itself, which means
# they cannot report that the instance has died: the alert and the thing it is
# watching fail together. These alarms are evaluated by CloudWatch, outside the
# box, so they still fire when it is gone.

resource "aws_sns_topic" "alerts" {
  name = "${var.project_name}-alerts"

  tags = { Name = "${var.project_name}-alerts" }
}

# Email is the only delivery that needs no further infrastructure. AWS sends a
# confirmation link first; the subscription stays "pending confirmation" until
# it is clicked, and nothing is delivered before then.
resource "aws_sns_topic_subscription" "email" {
  count = var.alert_email == "" ? 0 : 1

  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# EC2 reports two status checks. The instance check covers the operating
# system: a kernel panic, a full disk that stops it responding, an exhausted
# network stack. The system check covers the hardware underneath it.
resource "aws_cloudwatch_metric_alarm" "instance_status" {
  alarm_name        = "${var.project_name}-instance-status-failed"
  alarm_description = "The instance is not responding to its own status check. Prometheus on the box cannot tell anyone this."

  namespace   = "AWS/EC2"
  metric_name = "StatusCheckFailed_Instance"
  dimensions  = { InstanceId = aws_instance.app.id }

  statistic           = "Maximum"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 2

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
  # Missing data means the instance stopped reporting at all, which is itself
  # a failure. Treating it as "ok" would hide exactly the case these alarms
  # exist for.
  treat_missing_data = "breaching"

  tags = { Name = "${var.project_name}-instance-status-failed" }
}

resource "aws_cloudwatch_metric_alarm" "system_status" {
  alarm_name        = "${var.project_name}-system-status-failed"
  alarm_description = "The AWS hardware hosting the instance has failed. Needs a stop/start to move it, not a reboot."

  namespace   = "AWS/EC2"
  metric_name = "StatusCheckFailed_System"
  dimensions  = { InstanceId = aws_instance.app.id }

  statistic           = "Maximum"
  comparison_operator = "GreaterThanOrEqualToThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 2

  alarm_actions      = [aws_sns_topic.alerts.arn]
  ok_actions         = [aws_sns_topic.alerts.arn]
  treat_missing_data = "breaching"

  tags = { Name = "${var.project_name}-system-status-failed" }
}

# A box pinned at full CPU is usually about to stop answering. This is the
# early warning that the in-box alerts would report first, kept here as a
# second path in case they cannot.
resource "aws_cloudwatch_metric_alarm" "cpu_high" {
  alarm_name        = "${var.project_name}-cpu-high"
  alarm_description = "CPU above 85% for 15 minutes."

  namespace   = "AWS/EC2"
  metric_name = "CPUUtilization"
  dimensions  = { InstanceId = aws_instance.app.id }

  statistic           = "Average"
  comparison_operator = "GreaterThanThreshold"
  threshold           = 85
  period              = 300
  evaluation_periods  = 3

  alarm_actions = [aws_sns_topic.alerts.arn]
  ok_actions    = [aws_sns_topic.alerts.arn]
  # Unlike the status checks, missing CPU data on its own is not an incident:
  # the status check alarms already cover a dead instance.
  treat_missing_data = "notBreaching"

  tags = { Name = "${var.project_name}-cpu-high" }
}
