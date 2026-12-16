intent "k8s" {
  intent_type = "standard"
  joins = ["images"]
  target_pusher = "${var.k8s_pusher}"
  locked = false
  target {
    cluster = "${var.k8s_cluster}"
    namespace = "${var.k8s_namespace}"
  }
  asset "client" {
    type = "Compute"
    properties = {
      image = "$${intent.images.outputs.app.imageRef}"
      imagePullPolicy = "IfNotPresent"
      replicas = 1
      env = {
        PORT = "8080"
        PARTITION_NAME = "divb-shared"
        TARGET_URL = "${var.gcp_url_b}"
        AWS_TARGET_URL = "${var.aws_url_b}"
        TELEMETRY_BACKEND = "otlp"
        OTEL_SERVICE_NAME = "divb-shared.app.k8s-client"
        OTEL_EXPORTER_OTLP_ENDPOINT = "${var.otlp_endpoint}"
        OTEL_EXPORTER_OTLP_HEADERS = "${var.otlp_headers}"
        OTEL_RESOURCE_ATTRIBUTES = "guardian.partition=divb-shared,guardian_partition=divb-shared,guardian.intent=k8s,guardian.asset=client,guardian.asset.type=Compute,guardian.identity.kind=managed,guardian.provider=k8s"
        OTEL_PROPAGATORS = "tracecontext,baggage,xray"
        OTEL_TRACES_SAMPLER = "parentbased_always_on"
      }
      ports = [
        {
          containerPort = 8080
          name = "http"
          protocol = "TCP"
          servicePort = 8080
        },
      ]
      resources = {
        limits = {
          cpu = "250m"
          memory = "256Mi"
        }
        requests = {
          cpu = "50m"
          memory = "64Mi"
        }
      }
    }
  }
}
