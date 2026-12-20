package main

import (
	"bytes"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"log"
	"math/big"
	"net"
	"net/http"
	"os"
	"time"
)

// A short-lived service identity is generated per launch. The handshake file
// contains only the endpoint, CA and leaf public-key pin. The owner compares
// the file digest with the HAP before entering the code on the local PC.
type publicInfo struct {
	Protocol int    `json:"protocol"`
	Host     string `json:"host"`
	CA       string `json:"ca"`
	Pin      string `json:"pin"`
}

func randomHex(n int) string {
	b := make([]byte, n)
	if _, err := rand.Read(b); err != nil {
		panic(err)
	}
	return hex.EncodeToString(b)
}

func equal(a, b string) bool { return subtle.ConstantTimeCompare([]byte(a), []byte(b)) == 1 }

func certificate(now time.Time, host string) (tls.Certificate, publicInfo, error) {
	var none tls.Certificate
	var info publicInfo
	root, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return none, info, err
	}
	ca := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "MusicWorkbench Session CA"},
		NotBefore: now.Add(-10 * time.Minute), NotAfter: now.Add(13 * time.Hour),
		BasicConstraintsValid: true, IsCA: true, MaxPathLenZero: true, KeyUsage: x509.KeyUsageCertSign,
	}
	raw, err := x509.CreateCertificate(rand.Reader, ca, ca, &root.PublicKey, root)
	if err != nil {
		return none, info, err
	}
	signed, err := x509.ParseCertificate(raw)
	if err != nil {
		return none, info, err
	}
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return none, info, err
	}
	leaf := &x509.Certificate{
		SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "MusicWorkbench AMDL"},
		NotBefore: ca.NotBefore, NotAfter: ca.NotAfter, BasicConstraintsValid: true,
		IPAddresses: []net.IP{net.ParseIP(host)}, KeyUsage: x509.KeyUsageDigitalSignature,
		ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth},
	}
	der, err := x509.CreateCertificate(rand.Reader, leaf, signed, &key.PublicKey, root)
	if err != nil {
		return none, info, err
	}
	public, err := x509.MarshalPKIXPublicKey(&key.PublicKey)
	if err != nil {
		return none, info, err
	}
	pin := sha256.Sum256(public)
	info = publicInfo{2, host, string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: raw})), base64.StdEncoding.EncodeToString(pin[:])}
	leafCert, err := x509.ParseCertificate(der)
	if err != nil {
		return none, info, err
	}
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: key, Leaf: leafCert}, info, nil
}

func publicBytes(info publicInfo) ([]byte, string, error) {
	data, err := json.Marshal(info)
	if err != nil {
		return nil, "", err
	}
	data = append(data, '\n')
	sum := sha256.Sum256(data)
	return data, fmt.Sprintf("%x", sum[:10]), nil
}

func publicFile(path string, info publicInfo) (string, error) {
	data, fingerprint, err := publicBytes(info)
	if err != nil {
		return "", err
	}
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0644)
	if err != nil {
		return "", fmt.Errorf("choose a new public file: %w", err)
	}
	_, err = f.Write(data)
	closeErr := f.Close()
	if err != nil {
		return "", err
	}
	if closeErr != nil {
		return "", closeErr
	}
	return fingerprint, nil
}

// The text contains exactly the public file, including its final newline.
func publicText(info publicInfo) (string, string, error) {
	data, fingerprint, err := publicBytes(info)
	if err != nil {
		return "", "", err
	}
	return "MWB2." + base64.StdEncoding.EncodeToString(data), fingerprint, nil
}

// Only retire this invocation's generated public file. A changed or
// replaced export is not ours to remove. Ordinary server files persist.
func retireLink(path string, created os.FileInfo, info publicInfo) {
	if created == nil || !created.Mode().IsRegular() {
		return
	}
	current, err := os.Lstat(path)
	expected, marshalErr := json.Marshal(info)
	if err != nil || marshalErr != nil || !sameFile(created, current) || current.Size() != int64(len(expected)+1) {
		return
	}
	file, err := os.Open(path)
	if err != nil {
		return
	}
	defer file.Close()
	actual, err := io.ReadAll(io.LimitReader(file, current.Size()+1))
	last, statErr := os.Lstat(path)
	if err == nil && statErr == nil && sameFile(created, last) && bytes.Equal(actual, append(expected, '\n')) {
		_ = os.Remove(path)
	}
}

func serve(ctx context.Context, listener net.Listener, cert tls.Certificate, s *service) error {
	srv := &http.Server{Handler: s, ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 5 * time.Second,
		IdleTimeout: 12 * time.Second, WriteTimeout: 8 * time.Second, MaxHeaderBytes: 8192,
		ErrorLog: log.New(io.Discard, "", 0),
		TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12, Certificates: []tls.Certificate{cert},
			NextProtos: []string{"http/1.1"}},
	}
	done := make(chan struct{})
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		select {
		case <-done:
		case <-ctx.Done():
			// A managed session may stop from its own disconnect handler.
			// Let the client receive that final acknowledgement.
			grace, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			if srv.Shutdown(grace) != nil {
				_ = srv.Close()
			}
		}
	}()
	err := srv.Serve(tls.NewListener(listener, srv.TLSConfig))
	close(done)
	<-stopped
	if err == http.ErrServerClosed {
		return nil
	}
	return err
}

func pairingCode() string {
	n, err := rand.Int(rand.Reader, big.NewInt(1000000))
	if err != nil {
		panic(err)
	}
	return fmt.Sprintf("%06d", n)
}
