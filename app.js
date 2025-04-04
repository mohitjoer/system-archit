const express = require('express');
const app = express();
const PORT = 3000;

const mongoose = require('mongoose');
const user = require("./models/userschema.js");
const path = require("path");
const ejsmate = require("ejs-mate");
const ejs = require("ejs");


app.set('views', path.join(__dirname, 'views'));
app.set('view engine', 'ejs');
app.use(express.static(path.join(__dirname, "/public")));
app.use(express.urlencoded({ extended: true }));
app.engine('ejs', ejsmate);

const mongo_url = 'mongodb://127.0.0.1:27017/ccjo';
main()
    .then(() => console.log("Connected to DB"))
    .catch(err => console.log(err));

async function main() {
    await mongoose.connect(mongo_url);
}

app.get("/", (req, res) => {
    res.render("login.ejs");
});


app.post("/login", async (req, res) => {
    const userInput = req.body.input;
    const foundUser = await user.findOne({ mail: userInput.mail });
    if (!foundUser) {
        return res.redirect("/createaccount");
    }else{
            if (userInput.password === foundUser.password) {
            res.redirect("/home");
        }
    }
    
});

app.get("/createaccount", (req, res) => {
    res.render("createaccount.ejs");
});

app.post("/newuser", async (req, res) => {
    const userdat = new user(req.body.input);
    userdat.save();
    console.log(userdat);
    res.redirect("/");
});

app.get("/home", (req, res) => {
    res.render("home.ejs");
});


app.listen(PORT, () => {
    console.log(`Server is running on port ${PORT}`);
});