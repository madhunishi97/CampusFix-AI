/* CampusFix AI - client-side validation for the complaint form.
   These rules mirror validate_complaint() in app.py, which re-checks every
   submission on the server. */

(function () {
    "use strict";

    var form = document.getElementById("complaint-form");
    if (!form) {
        return;
    }

    var NAME_PATTERN = /^[A-Za-z][A-Za-z .'-]{1,79}$/;
    var LOCATION_MIN = 3;
    var LOCATION_MAX = 120;
    var DESCRIPTION_MIN = 15;
    var DESCRIPTION_MAX = 1000;

    var rules = {
        student_name: function (value) {
            if (!value) {
                return "Please enter your full name.";
            }
            if (!NAME_PATTERN.test(value)) {
                return "Enter 2-80 characters using letters, spaces, apostrophes, hyphens or full stops.";
            }
            return "";
        },
        department: function (value) {
            return value ? "" : "Please select your department.";
        },
        category: function (value) {
            return value ? "" : "Please select an issue category.";
        },
        location: function (value) {
            if (!value) {
                return "Please enter where the issue is on campus.";
            }
            if (value.length < LOCATION_MIN || value.length > LOCATION_MAX) {
                return "Location must be between " + LOCATION_MIN + " and " + LOCATION_MAX + " characters.";
            }
            return "";
        },
        description: function (value) {
            if (!value) {
                return "Please describe the issue.";
            }
            if (value.length < DESCRIPTION_MIN) {
                return "Please use at least " + DESCRIPTION_MIN + " characters so staff can understand the issue.";
            }
            if (value.length > DESCRIPTION_MAX) {
                return "Please keep the description under " + DESCRIPTION_MAX + " characters.";
            }
            return "";
        }
    };

    var submitButton = document.getElementById("submit-button");

    function fieldOf(input) {
        return input.closest(".field");
    }

    function errorBoxOf(input) {
        return document.getElementById(input.id + "-error");
    }

    function showError(input, message) {
        var field = fieldOf(input);
        var box = errorBoxOf(input);
        if (field) {
            field.classList.add("field--invalid");
        }
        if (box) {
            box.textContent = message;
        }
        input.setAttribute("aria-invalid", "true");
    }

    function clearError(input) {
        var field = fieldOf(input);
        var box = errorBoxOf(input);
        if (field) {
            field.classList.remove("field--invalid");
        }
        if (box) {
            box.textContent = "";
        }
        input.removeAttribute("aria-invalid");
    }

    function validateField(input) {
        var rule = rules[input.name];
        if (!rule) {
            return true;
        }
        var message = rule(input.value.trim());
        if (message) {
            showError(input, message);
            return false;
        }
        clearError(input);
        return true;
    }

    var fields = Object.keys(rules)
        .map(function (name) {
            return form.elements[name];
        })
        .filter(Boolean);

    fields.forEach(function (input) {
        var eventName = input.tagName === "SELECT" ? "change" : "input";
        input.addEventListener(eventName, function () {
            if (input.getAttribute("aria-invalid") === "true") {
                validateField(input);
            }
        });
        input.addEventListener("blur", function () {
            if (input.value.trim() !== "") {
                validateField(input);
            }
        });
    });

    var counter = document.getElementById("description-counter");
    var description = form.elements.description;

    function updateCounter() {
        if (!counter || !description) {
            return;
        }
        var max = Number(counter.getAttribute("data-max")) || DESCRIPTION_MAX;
        var length = description.value.length;
        counter.textContent = length + " / " + max + " characters";
        counter.classList.toggle("counter--over", length > max);
    }

    if (description) {
        description.addEventListener("input", updateCounter);
        updateCounter();
    }

    form.addEventListener("submit", function (event) {
        var firstInvalid = null;

        fields.forEach(function (input) {
            if (!validateField(input) && firstInvalid === null) {
                firstInvalid = input;
            }
        });

        if (firstInvalid !== null) {
            event.preventDefault();
            firstInvalid.focus();
            return;
        }

        if (submitButton) {
            submitButton.disabled = true;
            submitButton.textContent = "Submitting...";
        }
    });
})();
