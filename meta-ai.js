// EasyDm - Version Vercel + Gemini Gratuit
// Pas de localhost, pas de .env, tout passe par /api/generer

async function genererReponsesAvecMetaAI(message, personne, styles, nb, imageBase64) {
  const userPrompt = buildUserPrompt(message, personne, styles, nb);

  const response = await fetch('/api/generer', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      systemPrompt: SYSTEM_PROMPT,
      userPrompt: userPrompt,
      image: imageBase64 || null
    })
  });

  const data = await response.json();
  return data.reponses;
}

function afficherReponses(reponses) {
  const zone = document.getElementById('resultats');
  const liste = document.getElementById('listeReponses');
  zone.style.display = 'block';
  liste.innerHTML = reponses.map(r => `
    <div class="reponse"><span>${r}</span>
    <button onclick="copierReponse('${r.replace(/'/g, "\\'")}')">Copier</button></div>
  `).join('');
  zone.scrollIntoView({ behavior: 'smooth' });
}

function copierReponse(texte) {
  navigator.clipboard.writeText(texte);
  alert("Copié ! Colle-le dans WhatsApp 📋");
}