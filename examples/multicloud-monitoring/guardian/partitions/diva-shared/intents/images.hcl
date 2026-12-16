intent "images" {
  intent_type = "standard"
  target_pusher = "${var.k8s_pusher}"
  locked = false
  target {
    cluster = "${var.k8s_cluster}"
    namespace = "${var.k8s_namespace}"
  }
  asset "app" {
    type = "ImageBuild"
    properties = {
      buildContext = "${var.app_build_context}"
      dockerfile = "Dockerfile"
      registry = "${var.image_registry}"
      repository = "strata-multicloud-app"
    }
  }
}
