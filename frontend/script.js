document.addEventListener("DOMContentLoaded", () => {
    let globalSessionLogs = []; // Stores logs so the sidebar can access them
    
    // --- 1. REAL DATABASE LOGIN LOGIC ---
    const loginForm = document.getElementById("loginForm");
    
    if (loginForm) {
        loginForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const username = document.getElementById("username").value;
            const password = document.getElementById("password").value;
            const errorMsg = document.getElementById("errorMessage");

            try {
                // Send credentials to Flask
                const response = await fetch("http://127.0.0.1:5000/login", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ username, password })
                });

                const data = await response.json();

                if (response.ok) {
                    // Save the role to browser memory!
                    localStorage.setItem("userRole", data.role);
                    window.location.href = "dashboard.html";
                } else {
                    errorMsg.textContent = data.error || "Invalid Admin ID or Password.";
                }
            } catch (error) {
                console.error("Login Error:", error);
                errorMsg.textContent = "Cannot connect to server.";
            }
        });
    }

    // --- 2. ROLE-BASED DASHBOARD ENFORCEMENT ---
    const isDashboard = document.querySelector(".dashboard-body");
    if (isDashboard) {
        const userRole = localStorage.getItem("userRole");

        // Redirect to login if they bypassed the login screen
        if (!userRole) {
            window.location.href = "index.html";
            return;
        }

        // --- APPLY RESTRICTIONS BASED ON ROLE ---
        if (userRole === "parent") {
            // Hide City Feed and Corporate links
            const navLinks = document.querySelectorAll('.nav-links li');
            if (navLinks.length >= 3) {
                navLinks[0].style.display = 'none'; // Live City Feed
                navLinks[2].style.display = 'none'; // Corporate Fleets
            }
            
            // Hide the upload section completely
            const videoSection = document.querySelector('.video-section');
            if (videoSection) {
                videoSection.innerHTML = `
                    <div style="text-align:center; padding: 3rem; color: var(--text-muted);">
                        <h3>School Transport Monitoring</h3>
                        <p style="margin-top:1rem;">Your child's transport route is currently safe and secure.</p>
                        <p>No active alerts for Bus #42.</p>
                    </div>`;
            }
        } 
        else if (userRole === "corporate") {
            // Hide City Feed and School links
            const navLinks = document.querySelectorAll('.nav-links li');
            if (navLinks.length >= 3) {
                navLinks[0].style.display = 'none'; 
                navLinks[1].style.display = 'none'; 
            }
        }
        // If role === "admin", do nothing. They see everything!
    }

    // --- 3. LOGOUT LOGIC ---
    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", () => {
            localStorage.removeItem("userRole"); // Clear the role memory
            window.location.href = "index.html";
        });
    }

    // --- 4. POPULATE MOCK ALERTS (Updated for Behavior tag) ---
    const alertList = document.getElementById("alertList");
    if (alertList && isDashboard) {
        const mockAlerts = [
            { time: "Just now", type: "crash", text: "Accident Detected! IDs: 4, 7" },
            { time: "2 mins ago", type: "helmet", text: "Helmet Violation. Plate: KA01AB1234" },
            { time: "15 mins ago", type: "behavior", text: "Driver Distraction (Using Phone)! ID: 12" },
            { time: "1 hour ago", type: "crash", text: "Accident Detected! Sent alert to nearest hospital." }
        ];

        alertList.innerHTML = ""; // Clear list
        mockAlerts.forEach(alert => {
            const li = document.createElement("li");
            // Choose the right color class
            const tagClass = alert.type === "crash" ? "tag-crash" : (alert.type === "behavior" ? "tag-behavior" : "tag-helmet");
            
            li.innerHTML = `
                <span class="alert-time">${alert.time}</span>
                <span class="${tagClass}">[${alert.type.toUpperCase()}]</span> ${alert.text}
            `;
            alertList.appendChild(li);
        });
    }

    // --- 5. VIDEO UPLOAD & STREAM LOGIC ---
    const uploadBtn = document.getElementById("uploadBtn");
    const videoUpload = document.getElementById("videoUpload");
    const videoStatus = document.getElementById("videoStatus");
    const aiVideo = document.getElementById("aiVideo");

    if (uploadBtn && videoUpload) {
        uploadBtn.addEventListener("click", () => {
            videoUpload.click();
        });

        videoUpload.addEventListener("change", async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            videoStatus.textContent = "Uploading and Initializing AI... (Check Python Terminal!)";
            videoStatus.style.display = "block";
            
            if (aiVideo) {
                aiVideo.style.display = "none";
            }

            const formData = new FormData();
            formData.append("video", file);

            // Grab the dropdown selection (if it exists)
            const cameraTypeDropdown = document.getElementById("cameraType");
            if (cameraTypeDropdown) {
                formData.append("camera_type", cameraTypeDropdown.value);
            }
            
            try {
                const response = await fetch("http://127.0.0.1:5000/upload_video", {
                    method: "POST",
                    body: formData
                });

                if (response.ok) {
                    const data = await response.json(); 
                    
                    // SAVE LOGS GLOBALLY FOR THE MODAL
                    globalSessionLogs = data.logs; 
                    
                    // --- NEW: Check if there is a video to show ---
                    if (data.video_url) {
                        videoStatus.style.display = "none";
                        if (aiVideo) {
                            aiVideo.style.display = "block";
                            aiVideo.src = data.video_url + "?" + new Date().getTime(); 
                        }
                    } else {
                        // Hide player and show storage optimized message
                        if (aiVideo) aiVideo.style.display = "none";
                        videoStatus.textContent = "✅ Processing Complete. (Video stream disabled to optimize storage for Driver Cabin). Check violation logs below.";
                        videoStatus.style.color = "#10b981"; // Make text green
                        videoStatus.style.display = "block";
                    }

                    // --- NEW: UPDATE THE DASHBOARD STAT NUMBERS ---
                    if (data.stats) {
                        const vehEl = document.getElementById("statVehicles");
                        if (vehEl) vehEl.textContent = data.stats.vehicles;
                        
                        const crashEl = document.getElementById("statCrashes");
                        if (crashEl) crashEl.textContent = data.stats.crashes;
                        
                        const helmetEl = document.getElementById("statHelmets");
                        if (helmetEl) helmetEl.textContent = data.stats.helmets;

                        const behaviorEl = document.getElementById("statBehavior");
                        if (behaviorEl) behaviorEl.textContent = data.stats.behaviors;
                    }

                    videoStatus.style.display = "none";
                    if (aiVideo) {
                        aiVideo.style.display = "block";
                        aiVideo.src = data.video_url + "?" + new Date().getTime(); 
                    }

                    // --- POPULATE REAL LOGS ON DASHBOARD SIDEBAR ---
                    const alertList = document.getElementById("alertList");
                    if (alertList && data.logs) {
                        alertList.innerHTML = ""; 
                        
                        if (data.logs.length === 0) {
                            alertList.innerHTML = "<li style='padding: 1rem;'>No violations detected.</li>";
                        } else {
                            data.logs.forEach(log => {
                                const li = document.createElement("li");
                                
                                li.style.cursor = "pointer";
                                li.style.transition = "background 0.3s";
                                li.onmouseover = () => li.style.backgroundColor = "rgba(59, 130, 246, 0.1)"; 
                                li.onmouseout = () => li.style.backgroundColor = "transparent";
                                li.onclick = () => window.open(log.image, '_blank');

                                // Handle behavior color tag
                                const tagClass = log.type === "crash" ? "tag-crash" : (log.type === "behavior" ? "tag-behavior" : "tag-helmet");
                                
                                li.innerHTML = `
                                    <span class="alert-time">${log.time}</span>
                                    <span class="${tagClass}">[${log.type.toUpperCase()}]</span> 
                                    ${log.text}
                                    <br><small style="color: #3b82f6; font-weight: 600; margin-top: 5px; display: inline-block;">📸 Click to view evidence</small>
                                `;
                                alertList.appendChild(li);
                            });
                        }
                    }
                }
            } catch (error) {
                console.error("Error:", error);
                videoStatus.textContent = "❌ Backend server is not running.";
            }
        });
    }

    // --- 6. SIDEBAR VIOLATION LOGS MODAL LOGIC ---
    const viewLogsBtn = document.getElementById("viewLogsBtn");
    const logsModal = document.getElementById("logsModal");
    const closeLogsBtn = document.getElementById("closeLogsBtn");
    const logsTableBody = document.getElementById("logsTableBody");

    if (viewLogsBtn && logsModal) {
        viewLogsBtn.addEventListener("click", (e) => {
            e.preventDefault();
            logsModal.style.display = "block";
            
            logsTableBody.innerHTML = ""; 
            
            if (globalSessionLogs.length === 0) {
                logsTableBody.innerHTML = "<tr><td colspan='4' style='text-align:center;'>No violations recorded in this session.</td></tr>";
            } else {
                globalSessionLogs.forEach(log => {
                    const tr = document.createElement("tr");
                    // Handle behavior color tag in the table
                    const tagClass = log.type === "crash" ? "tag-crash" : (log.type === "behavior" ? "tag-behavior" : "tag-helmet");
                    
                    // --- NEW: Add WhatsApp Button only for Crashes ---
                    let actionHtml = "";
                    if (log.type === "crash") {
                        actionHtml = `
                            <br>
                            <button onclick="sendWhatsAppSOS('${log.time}', '${log.text}', '${log.image}')" 
                                style="background: #25D366; color: white; border: none; padding: 6px 12px; border-radius: 4px; cursor: pointer; margin-top: 8px; font-weight: bold; font-size: 0.85rem;">
                                💬 Alert Ambulance
                            </button>
                        `;
                    }
                    
                    tr.innerHTML = `
                        <td style="font-weight:600;">${log.time}</td>
                        <td><span class="${tagClass}">[${log.type.toUpperCase()}]</span></td>
                        <td>${log.text} ${actionHtml}</td>
                        <td>
                            <a href="${log.image}" target="_blank">
                                <img src="${log.image}" class="evidence-thumb" title="Click to open full evidence">
                            </a>
                        </td>
                    `;
                    logsTableBody.appendChild(tr);
                });
            }
        });

        closeLogsBtn.addEventListener("click", () => {
            logsModal.style.display = "none";
        });

        window.addEventListener("click", (e) => {
            if (e.target === logsModal) {
                logsModal.style.display = "none";
            }
        });
    }
});

// --- NEW: Global Function to Send SOS ---
async function sendWhatsAppSOS(time, text, image_url) {
    alert("⏳ Dispatching SOS to Ambulance...");
    try {
        const response = await fetch("http://127.0.0.1:5000/send_whatsapp", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ time: time, text: text, image_url: image_url })
        });
        
        const data = await response.json();
        if (response.ok) {
            alert("✅ SUCCESS: WhatsApp Alert sent to Ambulance Driver!");
        } else {
            alert("❌ ERROR: " + data.error);
        }
    } catch (error) {
        console.error("SOS Error:", error);
        alert("❌ Failed to connect to server.");
    }
}

