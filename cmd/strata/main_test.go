package main

import (
	"io"
	"os"
	"strings"
	"testing"
)

func captureStdout(t *testing.T, fn func() error) (string, error) {
	t.Helper()
	old := os.Stdout
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	os.Stdout = w
	runErr := fn()
	_ = w.Close()
	os.Stdout = old
	data, _ := io.ReadAll(r)
	_ = r.Close()
	return string(data), runErr
}

func TestCmdUpRejectsInvalidAtlasMode(t *testing.T) {
	if err := cmdUp([]string{"--atlas-mode", "invalid"}); err == nil {
		t.Fatal("expected invalid --atlas-mode to fail")
	}
}

func TestCmdUpDryRunWiresAtlas(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{
			"--dry-run", "--skip-cluster",
			"--atlas-mode", "active",
			"--atlas-gateway=true",
			"--atlas-monofs-router", "local",
			"--values", "custom.yaml",
		})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run: %v", err)
	}
	for _, want := range []string{
		"atlas.enabled=true",
		"atlas.mode=active",
		"atlas.gatewayEnabled=true",
		"atlas.monofsRouter=local",
		"atlas.defaultPoolSet.enabled=true",
		"atlas.defaultPoolSet.name=default",
		"--values custom.yaml",
		"atlas.strata.local",
		"atlas-gateway.strata.local",
		"app.kubernetes.io/name=atlas",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("dry-run output missing %q:\n%s", want, out)
		}
	}
}

func TestCmdUpDryRunWiresFCBGCPProject(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{
			"--dry-run", "--skip-cluster",
			"--gcp-project", "my-gcp-project",
			"--values", "custom.yaml",
		})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run: %v", err)
	}
	if !strings.Contains(out, "fcb.projectId=my-gcp-project") {
		t.Fatalf("dry-run output missing fcb.projectId override:\n%s", out)
	}

	t.Setenv("STRATA_FCB_GCP_PROJECT_ID", "env-gcp-project")
	out, err = captureStdout(t, func() error {
		return cmdUp([]string{"--dry-run", "--skip-cluster", "--values", "custom.yaml"})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run env: %v", err)
	}
	if !strings.Contains(out, "fcb.projectId=env-gcp-project") {
		t.Fatalf("dry-run output missing env fcb.projectId override:\n%s", out)
	}
}

func TestCmdUpDryRunDisablesAtlas(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{"--dry-run", "--skip-cluster", "--atlas=false"})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run: %v", err)
	}
	if !strings.Contains(out, "atlas.enabled=false") || !strings.Contains(out, "atlas.gatewayEnabled=false") ||
		!strings.Contains(out, "atlas.defaultPoolSet.enabled=false") {
		t.Fatalf("dry-run output did not disable Atlas:\n%s", out)
	}
	if strings.Contains(out, "atlas.strata.local") {
		t.Fatalf("disabled Atlas should not be printed in /etc/hosts line:\n%s", out)
	}
}

func TestSelectStrataClusters(t *testing.T) {
	all := []string{"kind", "strata", "strata-dev", "strata-region-b", "other", "strata-dev", ""}
	got := selectStrataClusters(all, "strata-dev")
	want := []string{"strata", "strata-dev", "strata-region-b"}
	if strings.Join(got, ",") != strings.Join(want, ",") {
		t.Fatalf("selectStrataClusters() = %v, want %v", got, want)
	}
	if got := selectStrataClusters([]string{"custom", "other"}, "custom"); strings.Join(got, ",") != "custom" {
		t.Fatalf("default cluster selection = %v, want [custom]", got)
	}
}

func writeFakeClusterCLI(t *testing.T, dir, name, script string) {
	t.Helper()
	path := dir + "/" + name
	if err := os.WriteFile(path, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
}

func TestCmdDownDryRunDeletesAllStrataClusters(t *testing.T) {
	bin := t.TempDir()
	writeFakeClusterCLI(t, bin, "kind", `#!/bin/sh
if [ "$1" = "get" ] && [ "$2" = "clusters" ]; then
  printf 'kind\nother\nstrata-dev\nstrata-region-b\n'
  exit 0
fi
exit 1
`)
	writeFakeClusterCLI(t, bin, "k3d", `#!/bin/sh
exit 0
`)
	t.Setenv("PATH", bin+":"+os.Getenv("PATH"))
	out, err := captureStdout(t, func() error {
		return cmdDown([]string{"--dry-run", "--delete-cluster"})
	})
	if err != nil {
		t.Fatalf("cmdDown dry-run: %v", err)
	}
	for _, want := range []string{
		"helm uninstall strata --namespace strata --kube-context kind-strata-dev",
		"helm uninstall strata --namespace strata --kube-context kind-strata-region-b",
		"kind delete cluster --name strata-dev",
		"kind delete cluster --name strata-region-b",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("dry-run output missing %q:\n%s", want, out)
		}
	}
	if strings.Contains(out, "kind delete cluster --name other") ||
		strings.Contains(out, "kind delete cluster --name kind") {
		t.Fatalf("dry-run deleted a non-Strata cluster:\n%s", out)
	}
}

func TestCmdDownDryRunExplicitNameScopesDeletion(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdDown([]string{"--dry-run", "--delete-cluster", "--name", "strata-region-b"})
	})
	if err != nil {
		t.Fatalf("cmdDown dry-run: %v", err)
	}
	for _, want := range []string{
		"helm uninstall strata --namespace strata --kube-context kind-strata-region-b",
		"kind delete cluster --name strata-region-b",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("dry-run output missing %q:\n%s", want, out)
		}
	}
	if strings.Contains(out, "strata-dev") {
		t.Fatalf("explicit --name should not touch strata-dev:\n%s", out)
	}
}

func TestCmdUpDryRunWiresDefaultPoolSetAndClusterFlags(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{
			"--dry-run", "--skip-cluster",
			"--atlas-poolset", "prod",
			"--atlas-home-pool", "aws-eu",
			"--atlas-pool", "gcp-eu",
			"--atlas-cluster-name", "prod-gcp-eu-1",
			"--guardian-pusher", "k8s-gcp-eu",
			"--guardian-cluster", "prod-gcp-eu-1",
		})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run: %v", err)
	}
	for _, want := range []string{
		"atlas.defaultPoolSet.enabled=true",
		"atlas.defaultPoolSet.name=prod",
		"atlas.defaultPoolSet.homePool=aws-eu",
		"atlas.pool=gcp-eu",
		"atlas.clusterName=prod-gcp-eu-1",
		"guardian.pusherName=k8s-gcp-eu",
		"guardian.clusterName=prod-gcp-eu-1",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("dry-run output missing %q:\n%s", want, out)
		}
	}
}

func TestCmdUpRejectsInvalidTLSPQC(t *testing.T) {
	if err := cmdUp([]string{"--tls-pqc", "quantum-ish"}); err == nil {
		t.Fatal("expected invalid --tls-pqc to fail")
	}
}

func TestCmdUpDryRunWiresPQCFlags(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{
			"--dry-run", "--skip-cluster",
			"--tls-pqc", "required",
			"--pq-require-commit-sig",
		})
	})
	if err != nil {
		t.Fatalf("cmdUp dry-run: %v", err)
	}
	for _, want := range []string{
		"tls.pqc=required",
		"monofs.pqRequireCommitSig=true",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("dry-run output missing %q:\n%s", want, out)
		}
	}
}

func TestCmdUpDryRunVPN(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdUp([]string{"--dry-run", "--skip-cluster", "--vpn"})
	})
	if err != nil {
		t.Fatalf("cmdUp --vpn dry-run: %v", err)
	}
	for _, want := range []string{
		"fencepost.enabled=true",
		"fencepost.clusterName=strata-dev",
		"fencepost.control.externalUrl=http://",
		"fencepost.connector.advertiseEndpoints=",
		":41820",
		"Fencepost VPN is ready.",
		"fencepost://join?",
		"fencepost-setup.exe",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("vpn dry-run output missing %q:\n%s", want, out)
		}
	}
	if strings.Contains(out, "Add to /etc/hosts") {
		t.Fatalf("--vpn should skip the legacy /etc/hosts banner:\n%s", out)
	}
}

func TestCmdUpVPNExistingRequiresURL(t *testing.T) {
	_, err := captureStdout(t, func() error {
		return cmdUp([]string{"--dry-run", "--skip-cluster", "--cluster", "existing", "--vpn"})
	})
	if err == nil || !strings.Contains(err.Error(), "--fencepost-url is required") {
		t.Fatalf("expected --fencepost-url requirement, got %v", err)
	}
}

func TestCmdStatusDryRunVPN(t *testing.T) {
	out, err := captureStdout(t, func() error {
		return cmdStatus([]string{"--dry-run", "--vpn"})
	})
	if err != nil {
		t.Fatalf("cmdStatus --vpn dry-run: %v", err)
	}
	for _, want := range []string{
		"Fencepost VPN is ready.",
		"http://127.0.0.1:41899",
		"fencepost://join?",
		"fencepost-setup.exe",
		"fencepost-setup.sh",
	} {
		if !strings.Contains(out, want) {
			t.Fatalf("status --vpn output missing %q:\n%s", want, out)
		}
	}
}
