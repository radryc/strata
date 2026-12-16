partition "aws-app" {
  metadata {
    labels = {
      role = "application"
    }
  }
  deletion_policy = "destroy"
  labels = {
    stack = "aws"
    component = "aws-app"
    topology = "cdk"
    managedBy = "guardian"
  }
  reconciliation {
    mode = "auto"
    interval = "1m"
  }
}
