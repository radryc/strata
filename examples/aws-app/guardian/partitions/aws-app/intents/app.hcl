intent "app" {
  intent_type = "standard"
  implementation = "cdk"
  target_pusher = "aws-123456789012"
  locked = false
  target {
    region = "eu-west-1"
    account = "123456789012"
  }
  asset "onboarding-app-stack" {
    type = "CDKStack"
    payload = {
      aws = "/partitions/aws-app/payloads/stack.yaml"
    }
    properties = {
      context = {
        appName = "onboarding-app"
      }
    }
  }
}
