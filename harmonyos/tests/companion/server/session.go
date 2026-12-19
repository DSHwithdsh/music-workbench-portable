package main

import (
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
	"encoding/pem"
	"fmt"
	"math/big"
	"net"
	"sync"
	"time"
)

type publicInfo struct {
	Protocol int    `json:"protocol"`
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

func certificate(now time.Time) (tls.Certificate, publicInfo, error) {
	var none tls.Certificate
	var info publicInfo
	root, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		return none, info, err
	}
	ca := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "MWB temporary probe CA"},
		NotBefore: now.Add(-10 * time.Minute), NotAfter: now.Add(time.Hour),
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
		SerialNumber: big.NewInt(2), Subject: pkix.Name{CommonName: "MWB local test"},
		NotBefore: ca.NotBefore, NotAfter: ca.NotAfter, BasicConstraintsValid: true,
		IPAddresses: []net.IP{net.IPv4(127, 0, 0, 1)}, KeyUsage: x509.KeyUsageDigitalSignature,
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
	info = publicInfo{1, string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: raw})), base64.StdEncoding.EncodeToString(pin[:])}
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: key}, info, nil
}

const codeLifetime = 120 * time.Second
const maxAttempts = 5
const maxTasks = 16

type lab struct {
	sync.Mutex
	host     string
	now      func() time.Time
	code     string
	deadline time.Time
	failed   int
	token    string
	jobs     map[string]*task
	keys     map[string]string
}

func newLab(host string) *lab {
	return &lab{host: host, now: time.Now, jobs: make(map[string]*task), keys: make(map[string]string)}
}

func (s *lab) renew() string {
	s.Lock()
	defer s.Unlock()
	if s.token != "" || s.now().Before(s.deadline) {
		return ""
	}
	n, err := rand.Int(rand.Reader, big.NewInt(1000000))
	if err != nil {
		panic(err)
	}
	s.code = fmt.Sprintf("%06d", n)
	s.failed = 0
	s.deadline = s.now().Add(codeLifetime)
	return s.code
}

func (s *lab) pair(code string) string {
	s.Lock()
	defer s.Unlock()
	if s.token != "" || s.code == "" || !s.now().Before(s.deadline) || s.failed >= maxAttempts {
		return ""
	}
	if !equal(code, s.code) {
		s.failed++
		return ""
	}
	s.code = ""
	s.token = randomHex(32)
	return s.token
}

func (s *lab) authorized(header string) bool {
	s.Lock()
	defer s.Unlock()
	return s.token != "" && equal(header, "Bearer "+s.token)
}
