/* BloodBridge — GSAP, ScrollTrigger, Particles & Micro-interaction Controller */
(() => {
  const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const loader = document.getElementById("bbLoader");

  function dismissLoader() {
    if (!loader) return;
    loader.classList.add("is-hidden");
    setTimeout(() => loader.remove(), 380);
  }

  if (document.readyState === "complete") {
    dismissLoader();
  } else {
    window.addEventListener("load", dismissLoader, { once: true });
    setTimeout(dismissLoader, 900);
  }

  // Button ripple effect
  document.addEventListener("click", (event) => {
    if (prefersReducedMotion) return;
    const btn = event.target.closest(".btn-red, .btn-outline-red, .auth-submit");
    if (!btn) return;
    const rect = btn.getBoundingClientRect();
    const ripple = document.createElement("span");
    const size = Math.max(rect.width, rect.height);
    ripple.className = "bb-ripple";
    ripple.style.width = `${size}px`;
    ripple.style.height = `${size}px`;
    ripple.style.left = `${event.clientX - rect.left - size / 2}px`;
    ripple.style.top = `${event.clientY - rect.top - size / 2}px`;
    btn.appendChild(ripple);
    ripple.addEventListener("animationend", () => ripple.remove(), { once: true });
  });

  // Number counting animation
  function animateCounter(el) {
    const target = Number(el.dataset.countup);
    if (!Number.isFinite(target)) return;
    if (prefersReducedMotion) {
      el.textContent = String(target);
      return;
    }
    const suffix = el.dataset.suffix || "";
    const duration = 1100;
    const start = performance.now();
    function tick(now) {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      el.textContent = `${Math.round(target * eased)}${suffix}`;
      if (progress < 1) requestAnimationFrame(tick);
    }
    requestAnimationFrame(tick);
  }

  const counters = document.querySelectorAll("[data-countup]");
  if (counters.length) {
    if ("IntersectionObserver" in window && !prefersReducedMotion) {
      const observer = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            animateCounter(entry.target);
            observer.unobserve(entry.target);
          }
        });
      }, { threshold: 0.2 });
      counters.forEach((c) => observer.observe(c));
    } else {
      counters.forEach(animateCounter);
    }
  }

  // Hero particle canvas
  const particleCanvas = document.getElementById("heroParticles");
  if (particleCanvas && !prefersReducedMotion) {
    const ctx = particleCanvas.getContext("2d");
    let width = 0;
    let height = 0;
    let particles = [];

    function resize() {
      width = particleCanvas.width = particleCanvas.offsetWidth;
      height = particleCanvas.height = particleCanvas.offsetHeight;
      const count = Math.min(48, Math.max(18, Math.floor(width / 32)));
      particles = Array.from({ length: count }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        r: Math.random() * 2.2 + 0.8,
        vx: (Math.random() - 0.5) * 0.35,
        vy: (Math.random() - 0.5) * 0.35,
        alpha: Math.random() * 0.45 + 0.15,
      }));
    }

    function draw() {
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < particles.length; i += 1) {
        const p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > width) p.vx *= -1;
        if (p.y < 0 || p.y > height) p.vy *= -1;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(255, 48, 79, ${p.alpha})`;
        ctx.fill();
      }
      requestAnimationFrame(draw);
    }

    resize();
    window.addEventListener("resize", resize);
    draw();
  }

  // GSAP + ScrollTrigger entrance & scroll animations (never hide emergency forms)
  if (!prefersReducedMotion && window.gsap) {
    if (window.ScrollTrigger) {
      window.gsap.registerPlugin(window.ScrollTrigger);
    }

    const heroStagger = document.querySelectorAll(".gsap-hero");
    if (heroStagger.length) {
      window.gsap.from(heroStagger, {
        y: 22,
        opacity: 0,
        duration: 0.75,
        stagger: 0.1,
        ease: "power3.out",
        clearProps: "transform,opacity",
      });
    }

    const statCards = document.querySelectorAll(".stat-card, .blood-group-card");
    if (statCards.length) {
      window.gsap.from(statCards, {
        y: 16,
        opacity: 0,
        duration: 0.5,
        stagger: 0.05,
        ease: "power2.out",
        clearProps: "transform,opacity",
      });
    }

    if (window.ScrollTrigger) {
      document.querySelectorAll(".gsap-reveal").forEach((section) => {
        window.gsap.from(section, {
          y: 28,
          opacity: 0,
          duration: 0.65,
          ease: "power2.out",
          clearProps: "transform,opacity",
          scrollTrigger: {
            trigger: section,
            start: "top 86%",
            once: true,
          },
        });
      });
    }
  }
})();
