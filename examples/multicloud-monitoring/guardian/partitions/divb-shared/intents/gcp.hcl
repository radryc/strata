intent "gcp" {
  intent_type = "standard"
  joins = ["images"]
  target_pusher = "${var.gcp_pusher}"
  locked = false
  target {
    region = "${var.gcp_region}"
    account = "${var.gcp_project}"
  }
  asset "app" {
    type = "Compute"
    properties = {
      image = "$${intent.images.outputs.app.imageRef}"
      imagePullPolicy = "IfNotPresent"
      replicas = 1
      env = {
        TELEMETRY_BACKEND = "gcp"
        OTEL_SERVICE_NAME = "divb-shared.app.gcp"
        OTEL_RESOURCE_ATTRIBUTES = "guardian.partition=divb-shared,guardian_partition=divb-shared,guardian.intent=gcp,guardian.asset=app,guardian.asset.type=Compute,guardian.identity.kind=managed,guardian.provider=gcp"
        OTEL_PROPAGATORS = "tracecontext,baggage"
        OTEL_TRACES_SAMPLER = "parentbased_always_on"
        TARGET_URL = "${var.aws_url_b}"
        PARTITION_NAME = "divb-shared"
      }
      ports = [
        {
          containerPort = 8080
          name = "http"
          protocol = "TCP"
          servicePort = 8080
        },
      ]
    }
  }
}
